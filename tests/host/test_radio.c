// Host tests for the SX127x driver and radio.c, compiled against a
// simulated SX1276 register file (SPI, reset line and LoRa mode rules).
// Build and run: make -C tests/host
//
// The simulator is deliberately small: registers, the FIFO pointer, the
// write-1-to-clear IRQ register, LongRangeMode only changing in sleep,
// reset restoring datasheet defaults, and (optionally) instant TxDone.

#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#include <assert.h>
#include "health.h"
#include "event_log.h"
#include "cdc_device.h"

static uint32_t FAULTS;
void health_report_fault(fault_flag_t f){ FAULTS|=f; }
void health_clear_fault(fault_flag_t f){ FAULTS&=~f; }
bool health_is_set(fault_flag_t f){ return FAULTS&f; }
static int event_lines=0;
void event_log_write(const char*l,size_t n){(void)l;(void)n;event_lines++;}
static int quiet=0; static int prints=0;
void cdc_printf(const char *fmt,...){ prints++; if(quiet) return; va_list a; va_start(a,fmt); printf("    cdc| "); vprintf(fmt,a); va_end(a); }

#include "../../common/radio/sx127x.c"
#include "../../common/radio/radio.c"
#include <stdio.h>
#include <assert.h>
spi_inst_t fake_spi0;
// ---- simulated SX1276 (LoRa register semantics relevant to the driver) ----
static bool *auto_txdone_p; static uint8_t R[128]; static uint8_t FIFO[256];
static int cs_low, phase; static uint8_t addr; static bool wr;
static bool reset_held; static bool absent;
static void chip_por(void){ memset(R,0,sizeof R); R[0x01]=0x09; R[0x06]=0x6C; R[0x07]=0x80; R[0x09]=0x4F; R[0x0B]=0x2B; R[0x0C]=0x20;
  R[0x0E]=0x80; R[0x1D]=0x72; R[0x1E]=0x70; R[0x1F]=0x64; R[0x21]=0x08; R[0x22]=0x01; R[0x23]=0xFF; R[0x31]=0xC3; R[0x33]=0x27;
  R[0x37]=0x0A; R[0x39]=0x12; R[0x42]=0x12; R[0x4D]=0x84; }
static uint8_t reg_read(uint8_t a){ if(a==0x00){ return FIFO[R[0x0D]++]; } return R[a]; }
static void reg_write(uint8_t a, uint8_t v){
  if(a==0x00){ FIFO[R[0x0D]++]=v; return; }
  if(a==0x12){ R[a]&=~v; return; }
  if(a==0x42) return;
  if(a==0x01){ uint8_t mode=R[1]&7; if(mode!=0){ v=(v&0x7F)|(R[1]&0x80);} R[1]=v; if((v&7)==3&&auto_txdone_p&&*auto_txdone_p){ R[0x12]|=0x08; R[1]=(R[1]&~7)|1; } return; }
  R[a]=v; }
static bool auto_txdone=true;
static uint8_t xfer(uint8_t b){ if(absent) return 0xFF; if(reset_held) return 0; if(phase==0){ addr=b&0x7F; wr=b&0x80; phase=1; return 0; }
  uint8_t r=0; if(wr) reg_write(addr,b); else r=reg_read(addr); if(addr!=0) addr++; return r; }
uint spi_init(spi_inst_t*s,uint b){(void)s;return b;} void spi_set_format(spi_inst_t*s,uint a,int b,int c,int d){(void)s;(void)a;(void)b;(void)c;(void)d;}
int spi_write_blocking(spi_inst_t*s,const uint8_t*src,size_t n){(void)s;assert(cs_low);for(size_t i=0;i<n;i++)xfer(src[i]);return n;}
int spi_read_blocking(spi_inst_t*s,uint8_t t,uint8_t*d,size_t n){(void)s;assert(cs_low);for(size_t i=0;i<n;i++)d[i]=xfer(t);return n;}
int spi_write_read_blocking(spi_inst_t*s,const uint8_t*src,uint8_t*d,size_t n){(void)s;assert(cs_low);for(size_t i=0;i<n;i++)d[i]=xfer(src[i]);return n;}
#define CS 17
#define RST 20
static bool rst_out, rst_level=true;
void gpio_set_function(uint p,int f){(void)p;(void)f;} void gpio_init(uint p){ if(p==RST){rst_out=false;} }
void gpio_put(uint p,bool v){ if(p==CS){ if(!v){cs_low=1;phase=0;} else cs_low=0; } if(p==RST){ rst_level=v; } if(p==RST&&rst_out){ reset_held=!v; } }
void gpio_set_dir(uint p,bool out){ if(p==RST){ rst_out=out; if(out){ reset_held=!rst_level; } else if(reset_held){ reset_held=false; chip_por(); } } }
void gpio_pull_up(uint p){(void)p;} void gpio_pull_down(uint p){(void)p;} bool gpio_get(uint p){(void)p;return false;}
static uint64_t NOW=1000000; uint64_t time_us_64(void){return NOW;}
void sleep_us(uint64_t u){NOW+=u;} void sleep_ms(uint32_t m){NOW+=(uint64_t)m*1000;}

static int fails=0;
#define CHECK(c) do{ if(!(c)){ printf("FAIL line %d: %s\n",__LINE__,#c); fails++; } }while(0)
static void run_for_us(uint64_t us){ uint64_t end=NOW+us; while(NOW<end){ NOW+=100; radio_task(); } }
static void inject_rx(const char*s,uint8_t irq,uint8_t hop){ size_t n=strlen(s); memcpy(FIFO+10,s,n); R[0x13]=n; R[0x10]=10; R[0x1A]=80; R[0x19]=20; R[0x1C]=hop; R[0x12]|=irq; }

static void test_driver(void){
  auto_txdone=false;   // this test checks the chip sits in TX mode after transmit_start

  chip_por();
  sx127x_t d; sx127x_pins_t p={ .spi=spi0,.spi_baud=8000000,.pin_miso=16,.pin_mosi=19,.pin_sck=18,.pin_cs=CS,.pin_reset=RST,.pin_dio0=6,.pin_dio1=7};
  sx127x_hw_init(&d,&p);
  sx127x_reset(&d);
  uint8_t ver=0; CHECK(sx127x_probe(&d,&ver)==SX127X_OK && ver==0x12);
  sx127x_config_t flight={434000000,9,SX127X_BW_250_KHZ,5,8,0x12,17,true};
  CHECK(sx127x_configure(&d,&flight)==SX127X_OK);
  CHECK(R[1]==0x89);                       // LoRa | LF | standby
  CHECK(R[6]==0x6C&&R[7]==0x80&&R[8]==0x00);
  CHECK(R[0x1D]==0x82); CHECK(R[0x1E]==0x94); CHECK(R[0x26]==0x04);
  CHECK(R[0x09]==0x8F); CHECK(R[0x4D]==0x84); CHECK(R[0x0B]==0x2B);
  CHECK(R[0x20]==0&&R[0x21]==8); CHECK(R[0x39]==0x12); CHECK(R[0x0E]==0&&R[0x0F]==0);
  CHECK(R[0x31]==0x43); CHECK(R[0x2F]==0x40&&R[0x30]==0x00&&R[0x36]==0x03); CHECK(R[0x37]==0x0A);
  CHECK(sx127x_verify_config(&d)==SX127X_OK);
  // beacon: LDO must be on for SF11/125k (16.384ms symbols) - the old driver got this wrong
  sx127x_config_t beacon={434000000,11,SX127X_BW_125_KHZ,5,8,0x12,17,true};
  CHECK(sx127x_configure(&d,&beacon)==SX127X_OK);
  CHECK(R[0x1D]==0x72); CHECK(R[0x1E]==0xB4); CHECK(R[0x26]==0x0C);
  sx127x_config_t sf10={434000000,10,SX127X_BW_125_KHZ,5,8,0x12,17,true}; CHECK(!ldo_required(&sf10));
  sx127x_config_t sf12_250={434000000,12,SX127X_BW_250_KHZ,5,8,0x12,17,true}; CHECK(ldo_required(&sf12_250));
  // 500k errata 2.1/2.3
  sx127x_config_t wide={434000000,7,SX127X_BW_500_KHZ,5,8,0x12,17,true};
  CHECK(sx127x_configure(&d,&wide)==SX127X_OK); CHECK(R[0x31]==0xC3); CHECK(R[0x36]==0x02&&R[0x3A]==0x7F);
  // time on air vs independently known values
  sx127x_config_t lw={868100000,12,SX127X_BW_125_KHZ,5,8,0x34,14,true};
  CHECK(sx127x_time_on_air_us(&lw,51)==2465792);          // LoRaWAN SF12 51B = 2465.792 ms
  sx127x_config_t lw7={868100000,7,SX127X_BW_125_KHZ,5,8,0x34,14,true};
  CHECK(sx127x_time_on_air_us(&lw7,51)==102656);           // SF7 51B = 102.656 ms
  CHECK(sx127x_time_on_air_us(&flight,32)==123392);
  CHECK(sx127x_time_on_air_us(&beacon,41)==1150976);       // the old config: ~1.15 s
  CHECK(sx127x_symbol_time_us(&beacon)==16384);
  // power
  CHECK(sx127x_configure(&d,&flight)==SX127X_OK);
  CHECK(sx127x_set_tx_power(&d,20)==SX127X_OK); CHECK(R[0x09]==0x8F&&R[0x4D]==0x87&&R[0x0B]==0x31);
  CHECK(sx127x_set_tx_power(&d,2)==SX127X_OK); CHECK(R[0x09]==0x80&&R[0x4D]==0x84&&R[0x0B]==0x2B);
  CHECK(sx127x_set_tx_power(&d,21)==SX127X_ERR_BAD_PARAM);
  CHECK(sx127x_verify_config(&d)==SX127X_OK);
  // TX
  uint8_t msg[]="HELLO";
  CHECK(sx127x_transmit_start(&d,msg,5)==SX127X_OK);
  CHECK(memcmp(FIFO,"HELLO",5)==0&&R[0x22]==5&&(R[1]&7)==3&&R[0x40]==0x40);
  CHECK(sx127x_set_tx_power(&d,10)==SX127X_ERR_MODE);       // refused mid-TX
  R[0x12]=0x08; CHECK(sx127x_get_irq_flags(&d)==0x08); sx127x_clear_irq_flags(&d,0x08); CHECK(R[0x12]==0);
  R[1]=0x89;
  // TX from sleep wakes first
  sx127x_set_mode(&d,SX127X_MODE_SLEEP); CHECK((R[1]&7)==0);
  CHECK(sx127x_transmit_start(&d,msg,5)==SX127X_OK && (R[1]&7)==3);
  R[1]=0x89;
  CHECK(sx127x_transmit_start(&d,msg,0)==SX127X_ERR_BAD_PARAM);
  // RX single timeout bits
  CHECK(sx127x_receive_single(&d,1023)==SX127X_OK); CHECK((R[0x1E]&3)==3&&R[0x1F]==0xFF&&(R[1]&7)==6&&R[0x40]==0);
  CHECK(sx127x_receive_single(&d,3)==SX127X_ERR_BAD_PARAM);
  CHECK(sx127x_verify_config(&d)==SX127X_OK);              // symb-timeout bits masked out of verify
  CHECK(sx127x_receive_continuous(&d)==SX127X_OK && (R[1]&7)==5);
  // RX packet read + metadata
  memcpy(FIFO+40,"ABCDEFG",7); R[0x13]=7; R[0x10]=40; R[0x1A]=100; R[0x19]=32; R[0x1C]=0x40; R[0x28]=0x00;R[0x29]=0x01;R[0x2A]=0x00;
  uint8_t buf[255]; sx127x_rx_info_t info;
  CHECK(sx127x_read_packet(&d,buf,255,&info)==7 && memcmp(buf,"ABCDEFG",7)==0);
  CHECK(info.rssi_dbm==-58 && info.snr_q4==32 && info.crc_present && info.freq_error_hz==67);
  R[0x1A]=50; R[0x19]=(uint8_t)(int8_t)-80; R[0x1C]=0; R[0x28]=0x0F;R[0x29]=0xFF;R[0x2A]=0x00;
  sx127x_read_packet(&d,buf,255,&info);
  CHECK(info.rssi_dbm==-134 && !info.crc_present && info.freq_error_hz==-67);
  CHECK(sx127x_read_packet(&d,buf,3,&info)==3 && info.length==7);
  // watchdog: register corruption, and a silent chip reset (back to FSK)
  R[0x1D]^=0x10; CHECK(sx127x_verify_config(&d)==SX127X_ERR_VERIFY); R[0x1D]^=0x10;
  CHECK(sx127x_verify_config(&d)==SX127X_OK);
  chip_por(); CHECK(sx127x_verify_config(&d)==SX127X_ERR_MODE);
  // reconfigure from FSK standby (the post-reset state) works
  CHECK(sx127x_configure(&d,&flight)==SX127X_OK && R[1]==0x89);
  // bad params never touch the chip
  sx127x_config_t bad=flight; bad.spreading_factor=6; CHECK(sx127x_configure(&d,&bad)==SX127X_ERR_BAD_PARAM);
  bad=flight; bad.bandwidth=(sx127x_bw_t)5; CHECK(sx127x_configure(&d,&bad)==SX127X_ERR_BAD_PARAM);
  bad=flight; bad.tx_power_dbm=1; CHECK(!sx127x_config_is_valid(&bad));
  // chip absent
  absent=true; CHECK(sx127x_probe(&d,&ver)==SX127X_ERR_NOT_FOUND);
  CHECK(sx127x_configure(&d,&flight)==SX127X_ERR_MODE && !d.configured);
  auto_txdone=true;
}

static void test_state_machine(void){

  printf("A: init\n");
  sx127x_pins_t pins={ .spi=spi0,.spi_baud=8000000,.pin_miso=16,.pin_mosi=19,.pin_sck=18,.pin_cs=CS,.pin_reset=RST,.pin_dio0=6,.pin_dio1=7};
  CHECK(!radio_reinit());
  CHECK(radio_init(&pins)); CHECK(radio_get_state()==RADIO_STATE_IDLE); CHECK(!FAULTS); CHECK(R[9]==0x8F); CHECK(R[1]==0x89);
  printf("B: tx done\n");
  CHECK(radio_send((const uint8_t*)"abc",3)); CHECK(radio_get_state()==RADIO_STATE_TX); CHECK(!radio_send((const uint8_t*)"x",1));
  run_for_us(2000); CHECK(radio_get_state()==RADIO_STATE_IDLE); CHECK(radio_get_stats()->tx_done==1); CHECK(R[0x12]==0);
  printf("C: tx timeouts -> recovery\n");
  auto_txdone=false;
  for(int i=0;i<3;i++){ CHECK(radio_send((const uint8_t*)"abc",3)); run_for_us(200000); }
  CHECK(radio_get_stats()->tx_timeouts==3);
  CHECK(radio_get_stats()->recoveries_started==1); CHECK(radio_get_stats()->recoveries_ok==1);
  CHECK(radio_get_state()==RADIO_STATE_IDLE); CHECK(R[1]==0x89 && R[0x1E]==0x94);
  auto_txdone=true;
  printf("D: watchdog catches silent chip reset\n");
  chip_por(); run_for_us(5200000);
  CHECK(radio_get_stats()->config_mismatches>=1); CHECK(radio_get_stats()->recoveries_ok==2); CHECK(R[1]==0x89); CHECK(!FAULTS);
  printf("E: chip disappears -> fault, quiet retries, comes back\n");
  absent=true; run_for_us(5200000);
  CHECK(radio_get_state()==RADIO_STATE_FAULT || radio_get_state()==RADIO_STATE_RECOVERING); CHECK(health_is_set(FAULT_RADIO_0));
  int p0=prints; run_for_us(10000000); CHECK(prints==p0); CHECK(radio_get_stats()->recovery_failures>=5);
  CHECK(!radio_send((const uint8_t*)"x",1));
  absent=false; chip_por(); run_for_us(2200000);
  CHECK(radio_get_state()==RADIO_STATE_IDLE); CHECK(!FAULTS);
  printf("F: listen + rx paths\n");
  radio_set_rest_mode(RADIO_REST_LISTEN); CHECK(radio_get_state()==RADIO_STATE_LISTEN); CHECK((R[1]&7)==5);
  inject_rx("hello",0x50,0x40); run_for_us(2000);
  radio_packet_t pk; CHECK(radio_receive(&pk)); CHECK(pk.len==5 && memcmp(pk.data,"hello",5)==0 && pk.snr_q4==20); CHECK(R[0x12]==0);
  CHECK(!radio_receive(&pk));
  inject_rx("bad",0x60,0x40); run_for_us(2000); CHECK(radio_get_stats()->rx_crc_errors==1);
  inject_rx("nocrc",0x40,0x00); run_for_us(2000); CHECK(radio_get_stats()->rx_no_crc==1); CHECK(!radio_receive(&pk));
  for(int i=0;i<5;i++){ inject_rx("q",0x40,0x40); run_for_us(2000); }
  CHECK(radio_get_stats()->rx_dropped==1); int n=0; while(radio_receive(&pk)) n++; CHECK(n==4);
  CHECK((R[1]&7)==5);
  printf("F2: send while listening returns to listen\n");
  CHECK(radio_send((const uint8_t*)"abc",3)); run_for_us(2000); CHECK(radio_get_state()==RADIO_STATE_LISTEN && (R[1]&7)==5);
  printf("G: rx window\n");
  CHECK(radio_open_rx_window(100)==101); CHECK(radio_get_state()==RADIO_STATE_RX_WINDOW); CHECK(R[0x1F]==49 && (R[0x1E]&3)==0 && (R[1]&7)==6);
  R[0x12]|=0x80; R[1]=0x89; run_for_us(2000);
  CHECK(radio_get_stats()->rx_window_timeouts==1); CHECK(radio_get_state()==RADIO_STATE_LISTEN);
  CHECK(radio_open_rx_window(100)>0); inject_rx("win",0x50,0x40); R[1]=0x89; run_for_us(2000);
  CHECK(radio_receive(&pk) && pk.len==3); CHECK(radio_get_state()==RADIO_STATE_LISTEN);
  CHECK(radio_open_rx_window(100)>0); run_for_us(2000000);   // no IRQ ever: safety deadline
  CHECK(radio_get_stats()->rx_window_timeouts==2); CHECK(radio_get_state()==RADIO_STATE_LISTEN);
  CHECK(radio_open_rx_window(999999)>0 && R[0x1F]==0xFF && (R[0x1E]&3)==3); R[0x12]|=0x80; R[1]=0x89; run_for_us(2000);
  printf("H: profile change\n");
  CHECK(radio_set_profile(RADIO_PROFILE_BEACON)); CHECK(R[0x26]==0x0C && R[0x1D]==0x72); CHECK(radio_get_state()==RADIO_STATE_LISTEN && (R[1]&7)==5);
  CHECK(radio_time_on_air_us(41)==1150976);
  printf("I: tx power while listening\n");
  CHECK(radio_set_tx_power(10)); CHECK(R[9]==0x88); CHECK((R[1]&7)==5);
  CHECK(!radio_set_tx_power(21)); CHECK(!radio_set_tx_power(1));
  CHECK(radio_set_profile(RADIO_PROFILE_FLIGHT)); CHECK(R[9]==0x88);   // power survives profile change
  printf("I2: tx from sleep returns to sleep\n");
  radio_set_rest_mode(RADIO_REST_SLEEP); CHECK((R[1]&7)==0);
  CHECK(radio_send((const uint8_t*)"z",1)); run_for_us(2000); CHECK(radio_get_state()==RADIO_STATE_SLEEP && (R[1]&7)==0);
  run_for_us(6000000); CHECK(radio_get_state()==RADIO_STATE_SLEEP);   // watchdog OK in sleep
  printf("J: shutdown\n");
  radio_set_rest_mode(RADIO_REST_LISTEN); CHECK(radio_send((const uint8_t*)"abc",3) || 1);
  radio_shutdown(); CHECK((R[1]&7)==0 && radio_get_state()==RADIO_STATE_SLEEP && radio_get_rest_mode()==RADIO_REST_SLEEP);
  printf("K: reinit, then boot with no chip\n");
  CHECK(radio_reinit()); CHECK((R[1]&7)==0);
  absent=true; CHECK(!radio_reinit()); CHECK(health_is_set(FAULT_RADIO_0)); CHECK(radio_get_state()==RADIO_STATE_FAULT);
  CHECK(event_lines>0);
  quiet=1; radio_print_status(); quiet=0;
}

static void test_link_additions(void){
  printf("L: packet flags, forward-bad, rx-in-progress, stats reset\n");
  absent=false; chip_por();
  CHECK(radio_reinit());
  radio_set_rest_mode(RADIO_REST_LISTEN); CHECK(radio_get_state()==RADIO_STATE_LISTEN);
  radio_packet_t pk; while(radio_receive(&pk)) {}

  radio_reset_stats();
  CHECK(radio_get_stats()->rx_packets==0 && radio_get_stats()->tx_done==0);

  inject_rx("good",0x50,0x40); run_for_us(2000);
  CHECK(radio_receive(&pk) && pk.crc_ok && pk.len==4 && pk.profile==(uint8_t)radio_get_profile());
  CHECK(radio_get_stats()->rx_packets==1);

  // Bad CRC: dropped by default, queued flagged when forwarding is on.
  inject_rx("bad",0x60,0x40); run_for_us(2000);
  CHECK(!radio_receive(&pk) && radio_get_stats()->rx_crc_errors==1);
  radio_set_forward_bad(true);
  inject_rx("bad",0x60,0x40); run_for_us(2000);
  CHECK(radio_receive(&pk) && !pk.crc_ok && pk.len==3);
  CHECK(radio_get_stats()->rx_crc_errors==2 && radio_get_stats()->rx_packets==1);
  // Header that claims no CRC: also only forwarded flagged.
  inject_rx("nocrc",0x40,0x00); run_for_us(2000);
  CHECK(radio_receive(&pk) && !pk.crc_ok && radio_get_stats()->rx_no_crc==1 && radio_get_stats()->rx_packets==1);
  radio_set_forward_bad(false);
  inject_rx("nocrc",0x40,0x00); run_for_us(2000);
  CHECK(!radio_receive(&pk));

  // Reception in progress = valid header seen, not done yet; only in LISTEN.
  R[0x12]=0x10; CHECK(radio_rx_in_progress());
  R[0x12]=0x00; CHECK(!radio_rx_in_progress());
  R[0x12]=0x10; radio_set_rest_mode(RADIO_REST_STANDBY); CHECK(!radio_rx_in_progress());
  R[0x12]=0x00;
}

int main(void){
  auto_txdone_p=&auto_txdone;
  chip_por();
  test_driver();
  absent=false; chip_por();
  test_state_machine();
  test_link_additions();
  printf(fails?"test_radio: %d FAILED\n":"test_radio: all passed\n",fails); return fails!=0;
}
