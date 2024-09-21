#include "flash_driver.h"


void flash_init() {
    // Initialize SPI at a defined frequency
    spi_init(SPI_PORT, SPI_CLK_FREQ);
    spi_set_format(SPI_PORT, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST); // Mode 0
    
    // Set up the Chip Select pin (CS_PIN)
    gpio_set_function(CS_PIN, GPIO_FUNC_SIO);
    gpio_set_dir(CS_PIN, GPIO_OUT);
    gpio_put(CS_PIN, 1);  // Deselect flash initially

    // Configure SPI pins for the appropriate SPI port
    gpio_set_function(CLK_PIN, GPIO_FUNC_SPI);   // Clock  
    gpio_set_function(MOSI_PIN, GPIO_FUNC_SPI);  // MOSI
    gpio_set_function(MISO_PIN, GPIO_FUNC_SPI);  // MISO

    flash_write_register(W25N_PROTECTION_REG, 0x00);
    flash_write_register(W25N_CONFIG_REG, 0x18);

}


// Helper function to poll for the write completion
static inline void flash_wait_for_completion() {
    uint8_t status;
    do {
        flash_select();
        uint8_t status_cmd[] = { W25N_READ_STATUS_CMD, 0xC0 };  // C0h is the Status Register 3
        spi_write_blocking(SPI_PORT, status_cmd, sizeof(status_cmd));
        spi_read_blocking(SPI_PORT, 0, &status, 1);
        flash_deselect();
    } while (status & 0x01);  // Check the busy flag (bit 0)
}



// Helper function to select/deselect the flash memory chip
static inline void flash_select() {
    gpio_put(CS_PIN, 0);  // Select flash (active low)
}

static inline void flash_deselect() {
    gpio_put(CS_PIN, 1);  // Deselect flash
}



int flash_read(const struct lfs_config *c, lfs_block_t block, lfs_off_t offset, void *buffer, lfs_size_t size) {
    flash_select();

    uint8_t cmd[] = {
        W25N_PAGE_READ_CMD,
        (uint8_t)((block & 0xFF0000) >> 16), 
        (uint8_t)((block & 0xFF00) >> 8), 
        (uint8_t)(block & 0xFF)
    };
    spi_write_blocking(SPI_PORT, cmd, sizeof(cmd));

   
    flash_deselect();
    flash_wait_for_completion();
    flash_select();

    uint8_t read_cmd[] = {
        W25N_READ_DATA_CMD, 
        (uint8_t)(offset >> 8), 
        (uint8_t)(offset & 0xFF)
    };
    spi_write_blocking(SPI_PORT, read_cmd, sizeof(read_cmd));

    //Read the dummy byte and discard it
    uint8_t dummy_byte;
    spi_read_blocking(SPI_PORT, 0, &dummy_byte, 1);  // Read 1 dummy byte

    spi_read_blocking(SPI_PORT, 0, buffer, size);

    flash_deselect();
    return 0;  // Return 0 on success
}




// Enable write operations
static inline void flash_write_enable() {
    flash_select();
    uint8_t cmd = W25N_WRITE_ENABLE_CMD;
    spi_write_blocking(SPI_PORT, &cmd, 1);
    flash_deselect();
}



int flash_write(const struct lfs_config *c, lfs_block_t block, lfs_off_t offset, const void *buffer, lfs_size_t size) {
    // Enable write operations
    flash_write_enable();

    // Load data into the buffer using Page Program command
    flash_select();
    uint8_t cmd[] = {
        W25N_PAGE_PROGRAM_CMD, 
        (uint8_t)(offset >> 8), 
        (uint8_t)(offset & 0xFF)
    };
    spi_write_blocking(SPI_PORT, cmd, sizeof(cmd));
    spi_write_blocking(SPI_PORT, buffer, size);  // Write data to buffer
    flash_deselect();

    // Execute the program operation to store the buffer into the flash
    flash_select();
    uint8_t exec_cmd[] = {
        W25N_PROGRAM_EXEC_CMD, 
        (uint8_t)((block & 0xFF0000)>> 16), 
        (uint8_t)((block & 0xFF00)>> 8), 
        (uint8_t)(block & 0xFF)
    };
    spi_write_blocking(SPI_PORT, exec_cmd, sizeof(exec_cmd));
    flash_deselect();

    // Wait for the write operation to complete
    flash_wait_for_completion();

    return 0;  // Return 0 on success
}


int flash_erase(const struct lfs_config *c, lfs_block_t block) {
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
    spi_write_blocking(SPI_PORT, cmd, sizeof(cmd));
    flash_deselect();

    // Wait for the erase operation to complete
    flash_wait_for_completion();

    return 0;  // Return 0 on success
}



int flash_sync(const struct lfs_config *c) {
    // Ensure that any pending operations are complete
    flash_wait_for_completion();

    return 0;  // Return 0 on success
}

void read_flash_id() {
    uint8_t cmd = W25N_JEDEC_ID;
    uint8_t id[4] = {0}; // 3 bytes for manufacturer, memory type, and capacity

    flash_select();

    // Send the JEDEC ID command (0x9F)
    spi_write_blocking(SPI_PORT, &cmd, 1);

    sleep_us(10);

    // Read the 3-byte JEDEC ID
    spi_read_blocking(SPI_PORT, 0x00, id, 4);

    flash_deselect();

    // Print the ID
    printf("Manufacturer ID: 0x%02X\n", id[1]);  // Should be 0xEF for Winbond
    printf("Memory Type: 0x%02X\n", id[2]);      // Should be 0xAB for W25N
    printf("Capacity: 0x%02X\n", id[3]);         // Should be 0x21 for W25N04KV
}



uint8_t flash_read_register(uint8_t reg_addr) {
    uint8_t cmd[] = { W25N_READ_REG_CMD, reg_addr };
    uint8_t reg_value = 0;

    // Select the flash chip
    flash_select();

    // Send the read register command
    spi_write_blocking(SPI_PORT, cmd, sizeof(cmd));

    // Read the register value
    spi_read_blocking(SPI_PORT, 0, &reg_value, 1);

    // Deselect the flash chip
    flash_deselect();

    return reg_value;
}


void flash_write_register(uint8_t reg_addr, uint8_t value) {
    uint8_t cmd[] = { W25N_WRITE_REG_CMD, reg_addr, value};

    // Select the flash chip
    flash_select();

    // Send the read register command
    spi_write_blocking(SPI_PORT, cmd, sizeof(cmd));

    // Deselect the flash chip
    flash_deselect();
}


