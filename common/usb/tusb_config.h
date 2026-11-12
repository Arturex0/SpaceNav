#ifndef _TUSB_CONFIG_H_
#define _TUSB_CONFIG_H_
// --------------------------------------------------------------------
// Common Configuration
// --------------------------------------------------------------------

#define CFG_TUD_ENABLED 1


#define CFG_TUSB_MCU                OPT_MCU_RP2040
#ifndef CFG_TUSB_OS
#define CFG_TUSB_OS OPT_OS_NONE
#endif
#define CFG_TUSB_RHPORT0_MODE       (OPT_MODE_DEVICE | OPT_MODE_FULL_SPEED)
#define CFG_TUSB_MEM_SECTION
#define CFG_TUSB_MEM_ALIGN          __attribute__((aligned(4)))

// --------------------------------------------------------------------
// Device Configuration
// --------------------------------------------------------------------

#define CFG_TUD_ENDPOINT0_SIZE      64

// --------------------------------------------------------------------
// Class Configuration
// --------------------------------------------------------------------

// Mass storage is per firmware: the SpaceNav board library turns it on
// (flight log offload over USB), the ground modem has no storage to expose.
#ifndef SPACENAV_USB_MSC
#define SPACENAV_USB_MSC 0
#endif
#define CFG_TUD_MSC                 SPACENAV_USB_MSC
#define CFG_TUD_CDC                 2     // console + device link (cdc_device.h)
#define CFG_TUD_HID                 0
#define CFG_TUD_MIDI                0
#define CFG_TUD_VENDOR              0

// MSC Buffer Sizes
#define CFG_TUD_MSC_EP_BUFSIZE      512

#define CFG_TUD_CDC_RX_BUFSIZE 512
#define CFG_TUD_CDC_TX_BUFSIZE 512
#define CFG_TUD_CDC_EP_BUFSIZE 64

#define CFG_TUD_ENDPOINT0_SIZE 64


#endif
