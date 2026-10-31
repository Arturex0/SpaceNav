#ifndef FLASH_DRIVER_H
#define FLASH_DRIVER_H

#include "pico/stdlib.h"
#include "hardware/spi.h"
#include "lfs.h"  // Include LittleFS if it's needed in the driver
#include <stdbool.h>


#define SPI_CLK_FREQ    1000000  // 50 MHz

// Command and size definitions for the W25N04KVZEIR
#define W25N_PAGE_READ_CMD      0x13  // Page Read command to load data into buffer
#define W25N_READ_DATA_CMD      0x03  // Read Data command to read from buffer
#define W25N_PAGE_PROGRAM_CMD   0x02  // Page Program command
#define W25N_PROGRAM_EXEC_CMD   0x10  // Program Execute command
#define W25N_WRITE_ENABLE_CMD   0x06  // Write Enable command
#define W25N_READ_STATUS_CMD    0x0F  // Status Register read command
#define W25N_BLOCK_ERASE_CMD    0xD8  // Block Erase command


#define W25N_JEDEC_ID           0x9F

// Expected JEDEC ID bytes for the W25N04KV - id[1]/id[2]/id[3] per
// read_flash_id()'s own layout (id[0] is a leading dummy byte).
#define W25N_EXPECTED_MANUFACTURER_ID 0xEF
#define W25N_EXPECTED_MEMORY_TYPE     0xAA //W25N QspiNAND family
#define W25N_EXPECTED_CAPACITY_ID     0x23 //4Gbit / 512MB 

#define W25N_READ_REG_CMD       0x05
#define W25N_WRITE_REG_CMD      0x01

#define W25N_PROTECTION_REG     0xA0
#define W25N_CONFIG_REG         0xB0
#define W25N_STATUS_REG         0xC0



// SPI Flash configuration for W25N04KV
#define W25N_PAGE_SIZE      2048 
#define W25N_PAGE_COUNT     262144
#define W25N_PAGE_OOB_SIZE  2112
#define W25N_BUFFER_SIZE    2176  
#define W25N_BLOCK_SIZE     131072 
#define W25N_BLOCK_COUNT    2048   
#define W25N_SECTOR_SIZE    512  
#define W25N_SECTOR_COUNT   W25N_PAGE_COUNT * (W25N_PAGE_SIZE / W25N_SECTOR_SIZE)


// SPI and GPIO pin configurations 
#define FLASH_SPI_PORT    spi1      
#define FLASH_CS_PIN      25         
#define FLASH_CLK_PIN     26
#define FLASH_MISO_PIN    24
#define FLASH_MOSI_PIN    27

// Function declarations
typedef enum {
    FLASH_ID_OK = 0,
    FLASH_ID_NOT_RESPONDING, // id bytes read back all-0x00 or all-0xFF - nothing on the bus
    FLASH_ID_MISMATCH,       // responds, but not with the expected W25N signature
} flash_id_status_t;

void flash_init();
bool flash_is_initialized();
flash_id_status_t flash_check_id(void);
int flash_read_lfs(const struct lfs_config *c, lfs_block_t block, lfs_off_t offset, void *buffer, lfs_size_t size);
int flash_write_lfs(const struct lfs_config *c, lfs_block_t block, lfs_off_t offset, const void *buffer, lfs_size_t size);
int flash_erase_lfs(const struct lfs_config *c, lfs_block_t block);
int flash_sync_lfs(const struct lfs_config *c);
uint8_t flash_read_register(uint8_t reg_cmd);
void flash_write_register(uint8_t reg_addr, uint8_t value);

// Helper functions
static inline void flash_select();
static inline void flash_deselect();
static inline bool flash_wait_for_completion();


int flash_read_first_20_pages(int page_number);
int flash_read(uint32_t page_address, uint32_t offset, void *buffer, uint32_t size);
void print_hex_data(uint8_t *data, uint32_t size);
int flash_write_test(uint32_t page_number);
int flash_write(uint32_t page_address, uint32_t offset, const void *buffer, uint32_t size);

int flash_erase(uint32_t page_address);


#endif // FLASH_DRIVER_H

