#include "tusb.h"
#include "pico/unique_id.h"

#include <string.h>

// Per-firmware identity, set as compile definitions by each firmware's
// CMakeLists.txt. Distinct PIDs matter, not just names: a host OS caches
// drivers per VID/PID, and the modem (CDC only) has a different interface
// layout from the SpaceNav boards (CDC + MSC).
#ifndef SPACENAV_USB_PRODUCT
#define SPACENAV_USB_PRODUCT "SpaceNav"
#endif

#ifndef SPACENAV_USB_PID
#define SPACENAV_USB_PID 0x4001
#endif

//--------------------------------------------------------------------+
// Device Descriptors
//--------------------------------------------------------------------+

tusb_desc_device_t const desc_device =
{
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = 0x0200,

    .bDeviceClass       = TUSB_CLASS_MISC,
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,

    .idVendor           = 0xCafe,
    .idProduct          = SPACENAV_USB_PID,
    .bcdDevice          = 0x0100,

    .iManufacturer      = 0x01,
    .iProduct           = 0x02,
    .iSerialNumber      = 0x03,

    .bNumConfigurations = 0x01
};

//--------------------------------------------------------------------+
// Configuration Descriptor
//--------------------------------------------------------------------+

// Interface 0/1: console CDC, 2/3: device link CDC (cdc_device.h), then
// mass storage when enabled. The console stays first so tools that just
// open "the" serial port of the device keep getting the human console.
enum {
  ITF_NUM_CDC_CONSOLE = 0,
  ITF_NUM_CDC_CONSOLE_DATA,
  ITF_NUM_CDC_LINK,
  ITF_NUM_CDC_LINK_DATA,
#if CFG_TUD_MSC
  ITF_NUM_MSC,
#endif
  ITF_NUM_TOTAL
};


#define EPNUM_CONSOLE_NOTIF 0x81
#define EPNUM_CONSOLE_OUT   0x02
#define EPNUM_CONSOLE_IN    0x82

#define EPNUM_LINK_NOTIF    0x83
#define EPNUM_LINK_OUT      0x04
#define EPNUM_LINK_IN       0x84

#define EPNUM_MSC_OUT       0x05
#define EPNUM_MSC_IN        0x85


#if CFG_TUD_MSC
#define CONFIG_TOTAL_LEN (TUD_CONFIG_DESC_LEN + 2 * TUD_CDC_DESC_LEN + TUD_MSC_DESC_LEN)
#else
#define CONFIG_TOTAL_LEN (TUD_CONFIG_DESC_LEN + 2 * TUD_CDC_DESC_LEN)
#endif


uint8_t const desc_configuration[] =
{
  // Config number, interface count, string index, total length, attribute, power in mA
  TUD_CONFIG_DESCRIPTOR(1, ITF_NUM_TOTAL, 0, CONFIG_TOTAL_LEN, TUSB_DESC_CONFIG_ATT_SELF_POWERED, 100),

  // Interface number, string index, EP notification address and size, EP data address (out, in) and size.
  TUD_CDC_DESCRIPTOR(ITF_NUM_CDC_CONSOLE, 4, EPNUM_CONSOLE_NOTIF, 8, EPNUM_CONSOLE_OUT, EPNUM_CONSOLE_IN, 64),
  TUD_CDC_DESCRIPTOR(ITF_NUM_CDC_LINK, 6, EPNUM_LINK_NOTIF, 8, EPNUM_LINK_OUT, EPNUM_LINK_IN, 64),

#if CFG_TUD_MSC
  // Interface number, string index, EP Out & EP In address, EP size
  TUD_MSC_DESCRIPTOR(ITF_NUM_MSC, 5, EPNUM_MSC_OUT, EPNUM_MSC_IN, 64)
#endif
};

//--------------------------------------------------------------------+
// String Descriptors
//--------------------------------------------------------------------+

#define STRID_SERIAL 3

char const* string_desc_arr[] =
{
  (const char[]) { 0x09, 0x04 },      // 0: Supported language is English (0x0409)
  "Atria Space",                      // 1: Manufacturer
  SPACENAV_USB_PRODUCT,               // 2: Product
  NULL,                               // 3: Serial - the chip's unique ID, filled in below
  "SpaceNav Console",                 // 4: console CDC
  "Mass Storage Interface",           // 5: MSC
  "SpaceNav Link"                     // 6: device link CDC
};

// Unique per board, so several devices plugged into one host (e.g. two
// ground modems) stay distinguishable - /dev/serial/by-id on Linux.
static char serial_str[2 * PICO_UNIQUE_BOARD_ID_SIZE_BYTES + 1];

#define DESC_STR_MAX_CHARS 31
static uint16_t _desc_str[DESC_STR_MAX_CHARS + 1];

//--------------------------------------------------------------------+
// TinyUSB Callbacks
//--------------------------------------------------------------------+

uint8_t const * tud_descriptor_device_cb(void)
{
  return (uint8_t const *) &desc_device;
}

uint8_t const * tud_descriptor_configuration_cb(uint8_t index)
{
  (void) index;
  return desc_configuration;
}

uint16_t const * tud_descriptor_string_cb(uint8_t index, uint16_t langid)
{
  (void) langid;
  size_t chr_count;

  if ( index == 0 ) {
    memcpy(&_desc_str[1], string_desc_arr[0], 2);
    chr_count = 1;
  } else {
    if ( !(index < sizeof(string_desc_arr)/sizeof(string_desc_arr[0])) ) return NULL;

    const char* str = string_desc_arr[index];
    if ( index == STRID_SERIAL ) {
      pico_get_unique_board_id_string(serial_str, sizeof(serial_str));
      str = serial_str;
    }

    chr_count = strlen(str);
    if ( chr_count > DESC_STR_MAX_CHARS ) chr_count = DESC_STR_MAX_CHARS;
    for(size_t i=0; i<chr_count; i++) {
      _desc_str[1+i] = (uint16_t)str[i];
    }
  }

  _desc_str[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2*chr_count + 2));
  return _desc_str;
}
