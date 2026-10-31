#include "flash_driver.h"
#include "cdc_device.h"
#include "pico/time.h"
#include <stdio.h>
// #include <stdbool.h>

bool flash_initialized = false;

void flash_init() {
    // Initialize SPI at a defined frequency
    spi_init(FLASH_SPI_PORT, SPI_CLK_FREQ);
    spi_set_format(FLASH_SPI_PORT, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST); // Mode 0
    
    // Set up the Chip Select pin (CS_PIN)
    gpio_set_function(FLASH_CS_PIN, GPIO_FUNC_SIO);
    gpio_set_dir(FLASH_CS_PIN, GPIO_OUT);
    gpio_put(FLASH_CS_PIN, 1);  // Deselect flash initially

    // Configure SPI pins for the appropriate SPI port
    gpio_set_function(FLASH_CLK_PIN, GPIO_FUNC_SPI);   // Clock  
    gpio_set_function(FLASH_MOSI_PIN, GPIO_FUNC_SPI);  // MOSI
    gpio_set_function(FLASH_MISO_PIN, GPIO_FUNC_SPI);  // MISO

    flash_write_register(W25N_PROTECTION_REG, 0x00);
    flash_write_register(W25N_CONFIG_REG, 0x18);

    flash_initialized = true;

}


bool flash_is_initialized(){
    return flash_initialized;
}


// Pure driver-level check: reads the JEDEC ID and reports what it found,
// without knowing anything about health.c/fault reporting - the caller
// (POST, in main.c) decides what each outcome means. "Not responding" and
// "wrong chip" are kept distinct because they imply different problems:
// a floating/dead bus vs. a real but unexpected part.
flash_id_status_t flash_check_id(void) {
    uint8_t cmd = W25N_JEDEC_ID;
    uint8_t id[4] = {0};

    flash_select();
    spi_write_blocking(FLASH_SPI_PORT, &cmd, 1);
    sleep_us(10);
    spi_read_blocking(FLASH_SPI_PORT, 0x00, id, 4);
    flash_deselect();

    bool all_zero = (id[1] == 0x00 && id[2] == 0x00 && id[3] == 0x00);
    bool all_ff   = (id[1] == 0xFF && id[2] == 0xFF && id[3] == 0xFF);
    if (all_zero || all_ff) {
        return FLASH_ID_NOT_RESPONDING;
    }

    if (id[1] != W25N_EXPECTED_MANUFACTURER_ID ||
        id[2] != W25N_EXPECTED_MEMORY_TYPE ||
        id[3] != W25N_EXPECTED_CAPACITY_ID) {

        cdc_printf("ERROR: Flash ID mismatch\n");
        cdc_printf("Expected: 0x%02X 0x%02X 0x%02X\n", W25N_EXPECTED_MANUFACTURER_ID, W25N_EXPECTED_MEMORY_TYPE, W25N_EXPECTED_CAPACITY_ID);
        cdc_printf("Actual:   0x%02X 0x%02X 0x%02X\n", id[1], id[2], id[3]);

        return FLASH_ID_MISMATCH;
    }

    return FLASH_ID_OK;
}


// Helper function to poll for the write completion.
// Bounded, rather than an unconditional spin - a NAND op that never clears
// busy (unexpected status, bad page address, a genuine hardware fault) must
// surface as a failure the caller can react to, not hang the whole device.
static inline bool flash_wait_for_completion() {
    uint8_t status;
    absolute_time_t deadline = make_timeout_time_ms(50);

    do {
        flash_select();
        uint8_t status_cmd[] = { W25N_READ_STATUS_CMD, W25N_STATUS_REG };  // C0h is the Status Register 3
        spi_write_blocking(FLASH_SPI_PORT, status_cmd, sizeof(status_cmd));
        spi_read_blocking(FLASH_SPI_PORT, 0, &status, 1);
        flash_deselect();

        if (!(status & 0x01)) {
            return true; // ready
        }
    } while (!time_reached(deadline));

    cdc_printf("ERROR: flash busy-wait timed out\n");
    return false;
}



// Helper function to select/deselect the flash memory chip
static inline void flash_select() {
    gpio_put(FLASH_CS_PIN, 0);  // Select flash (active low)
}

static inline void flash_deselect() {
    gpio_put(FLASH_CS_PIN, 1);  // Deselect flash
}



int flash_read_lfs(const struct lfs_config *c, lfs_block_t block, lfs_off_t offset, void *buffer, lfs_size_t size) {

    // printf("READ!!\n\n");

    // printf("block: %d, offset: %d\n", (uint32_t)(block), (uint32_t)(offset));

    // // Print the actual size of the data to be read
    // printf("Actual data size: %zu bytes\n", size);


    uint32_t pageInBlock = offset / W25N_PAGE_SIZE;
    offset = offset % W25N_PAGE_SIZE;
    block = block * 64 + pageInBlock;

    // printf("block: %d, offset: %d\n", (uint32_t)(block), (uint32_t)(offset));

    flash_select();

    uint8_t cmd[] = {
        W25N_PAGE_READ_CMD,
        (uint8_t)((block & 0xFF0000) >> 16), 
        (uint8_t)((block & 0xFF00) >> 8), 
        (uint8_t)(block & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));

   
    flash_deselect();
    if (!flash_wait_for_completion()) {
        return -1;
    }
    flash_select();

    uint8_t read_cmd[] = {
        W25N_READ_DATA_CMD,
        (uint8_t)(offset >> 8),
        (uint8_t)(offset & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, read_cmd, sizeof(read_cmd));

    //Read the dummy byte and discard it
    uint8_t dummy_byte;
    spi_read_blocking(FLASH_SPI_PORT, 0, &dummy_byte, 1);  // Read 1 dummy byte

    spi_read_blocking(FLASH_SPI_PORT, 0, buffer, size);

    flash_deselect();
    return 0;  // Return 0 on success
}




// Enable write operations
static inline void flash_write_enable() {
    flash_select();
    uint8_t cmd = W25N_WRITE_ENABLE_CMD;
    spi_write_blocking(FLASH_SPI_PORT, &cmd, 1);
    flash_deselect();
}



int flash_write_lfs(const struct lfs_config *c, lfs_block_t block, lfs_off_t offset, const void *buffer, lfs_size_t size) {

    

    // printf("WRITE!!\n\n");

    // printf("block: %d, offset: %d\n", (uint32_t)(block), (uint32_t)(offset));

    // // Print the actual size of the data to be read
    // printf("Actual data size: %zu bytes\n", size);


    uint32_t pageInBlock = offset / W25N_PAGE_SIZE;
    offset = offset % W25N_PAGE_SIZE;
    block = block * 64 + pageInBlock;

    // printf("block: %d, offset: %d\n", (uint32_t)(block), (uint32_t)(offset));

    flash_write_enable();

    // Load data into the buffer using Page Program command
    flash_select();
    uint8_t cmd[] = {
        W25N_PAGE_PROGRAM_CMD, 
        (uint8_t)(offset >> 8), 
        (uint8_t)(offset & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));
    spi_write_blocking(FLASH_SPI_PORT, buffer, size);  // Write data to buffer
    flash_deselect();

    // Execute the program operation to store the buffer into the flash
    flash_select();
    uint8_t exec_cmd[] = {
        W25N_PROGRAM_EXEC_CMD, 
        (uint8_t)((block & 0xFF0000)>> 16), 
        (uint8_t)((block & 0xFF00)>> 8), 
        (uint8_t)(block & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, exec_cmd, sizeof(exec_cmd));
    flash_deselect();

    // Wait for the write operation to complete
    if (!flash_wait_for_completion()) {
        return -1;
    }

    return 0;  // Return 0 on success
}


int flash_erase_lfs(const struct lfs_config *c, lfs_block_t block) {

    // printf("ERASE!!\n\n");

    // printf("block: %d\n", (uint32_t)(block));

    block = block * 64;

    // printf("block: %d\n", (uint32_t)(block));

    // Enable write operations
    flash_write_enable();

    // Send Block Erase command with the block address
    flash_select();
    uint8_t cmd[] = {
        W25N_BLOCK_ERASE_CMD, 
        (uint8_t)((block & 0xFF0000) >> 16), 
        (uint8_t)((block & 0xFF00) >> 8), 
        (uint8_t)(block & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));
    flash_deselect();

    // Wait for the erase operation to complete
    if (!flash_wait_for_completion()) {
        return -1;
    }

    return 0;  // Return 0 on success
}



int flash_sync_lfs(const struct lfs_config *c) {

    printf("flash_sunc called!!! \n \n");
    // Ensure that any pending operations are complete
    if (!flash_wait_for_completion()) {
        return -1;
    }

    return 0;  // Return 0 on success
}



uint8_t flash_read_register(uint8_t reg_addr) {
    uint8_t cmd[] = { W25N_READ_REG_CMD, reg_addr };
    uint8_t reg_value = 0;

    // Select the flash chip
    flash_select();

    // Send the read register command
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));

    // Read the register value
    spi_read_blocking(FLASH_SPI_PORT, 0, &reg_value, 1);

    // Deselect the flash chip
    flash_deselect();

    return reg_value;
}


void flash_write_register(uint8_t reg_addr, uint8_t value) {
    uint8_t cmd[] = { W25N_WRITE_REG_CMD, reg_addr, value};

    // Select the flash chip
    flash_select();

    // Send the read register command
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));

    // Deselect the flash chip
    flash_deselect();
}










void print_hex_data(uint8_t *data, uint32_t size) {
    // Build one row (16 bytes) per cdc_printf call instead of one call per
    // byte - a byte-at-a-time loop was firing 2000+ queued messages for a
    // single flash page, far more than the CDC TX queue could ever drain,
    // so most of it was silently dropped and rows ran together.
    char line[64];
    uint32_t pos = 0;

    for (uint32_t i = 0; i < size; i++) {
        pos += snprintf(line + pos, sizeof(line) - pos, "%02X ", data[i]);

        if ((i + 1) % 16 == 0) {
            cdc_printf("%s\n", line);
            pos = 0;
        }
    }

    if (pos > 0) {
        cdc_printf("%s\n", line);
    }

    cdc_printf("\n");
}



int flash_read_first_20_pages(int page_number) {
    uint8_t buffer[2112];  // Temporary buffer for storing each page's data
    
    for (int page = page_number; page < page_number + 20; page++) {

        // Call the flash_read_test function for each page
        int result = flash_read(page, 0, buffer, 2112);
        
        // If there is an error during the read operation, return the error code
        if (result != 0) {
            return result;
        }

        // Print page number and data in hex format
        printf("Page %d:\n", page);
        print_hex_data(buffer, 2112);
    }

    return 0;  // Return 0 on success
}







int flash_read(uint32_t page_address, uint32_t column_address, void *buffer, uint32_t size) {

    cdc_printf("Reading page_address: %lu, column_address: %lu, size: %lu\n", 
        (unsigned long)page_address, (unsigned long)column_address, (unsigned long)size);


    flash_select();

    uint8_t cmd[] = {
        W25N_PAGE_READ_CMD, 
        (uint8_t)((page_address & 0xFF0000) >> 16), 
        (uint8_t)((page_address & 0xFF00) >> 8), 
        (uint8_t)(page_address & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));

    flash_deselect();

    if (!flash_wait_for_completion()) {
        return -1;
    }

    flash_select();

    uint8_t read_cmd[] = {
        W25N_READ_DATA_CMD,
        (uint8_t)(column_address >> 8),
        (uint8_t)(column_address & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, read_cmd, sizeof(read_cmd));

    // Step 3: Read the dummy byte and discard it
    uint8_t dummy_byte;
    spi_read_blocking(FLASH_SPI_PORT, 0, &dummy_byte, 1);  // Read 1 dummy byte

    spi_read_blocking(FLASH_SPI_PORT, 0, buffer, size);

    flash_deselect();
    return 0;  // Return 0 on success
}





int flash_write_test(uint32_t page_address) {
    // Create a buffer and fill it with the letter 'A'
    char buffer[1024];
    memset(buffer, 'A', 1024);  // Fill the buffer with 'A'

    // The flash_write_test function requires the block number (page number),
    // offset (set to 0 for the start of the page), and the size (1024 bytes).
    uint32_t offset = 0;
    uint32_t size = 1024;  // 1024 bytes to write

    // Call the flash_write_test function to write the data
    return flash_write(page_address, offset, buffer, size);
}



// TODO: add error handlink to flash write 

int flash_write(uint32_t page_address, uint32_t column_address, const void *buffer, uint32_t size) {
    // Enable write operations
    flash_write_enable();

    // Load data into the buffer using Page Program command
    // column_address is the offset within the page
    flash_select();
    uint8_t cmd[] = {
        W25N_PAGE_PROGRAM_CMD, 
        (uint8_t)(column_address >> 8), 
        (uint8_t)(column_address & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));
    spi_write_blocking(FLASH_SPI_PORT, buffer, size);  // Write data to buffer
    flash_deselect();

    // Execute the program operation to store the buffer into the flash
    flash_select();
    uint8_t exec_cmd[] = {
        W25N_PROGRAM_EXEC_CMD, 
        (uint8_t)((page_address & 0xFF0000) >> 16), 
        (uint8_t)((page_address & 0xFF00) >> 8), 
        (uint8_t)(page_address & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, exec_cmd, sizeof(exec_cmd));
    flash_deselect();

    // Wait for the write operation to complete
    if (!flash_wait_for_completion()) {
        return -1;
    }

    return 0;  // Return 0 on success
}






int flash_erase(uint32_t page_address) {

    printf("ERASE!!\n\n");

    // printf("block: %d\n", (uint32_t)(block));

    printf("page_address: %d\n", (uint32_t)(page_address));

    // Enable write operations
    flash_write_enable();

    // Send Block Erase command with the block address
    flash_select();
    uint8_t cmd[] = {
        W25N_BLOCK_ERASE_CMD, 
        (uint8_t)((page_address & 0xFF0000) >> 16), 
        (uint8_t)((page_address & 0xFF00) >> 8), 
        (uint8_t)(page_address & 0xFF)
    };
    spi_write_blocking(FLASH_SPI_PORT, cmd, sizeof(cmd));
    flash_deselect();

    // Wait for the erase operation to complete
    if (!flash_wait_for_completion()) {
        return -1;
    }

    return 0;  // Return 0 on success
}














