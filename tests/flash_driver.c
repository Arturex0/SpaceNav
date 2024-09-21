

// TEST FUNCTIONS - shall be removed 

int flash_erase_test(uint32_t block);
int flash_read_test(uint32_t block, uint32_t offset, void *buffer, uint32_t size);
int flash_write_test(uint32_t block, uint32_t offset, const void *buffer, uint32_t size);


// TEST FUNNCTIONS


int flash_erase_test(uint32_t block) {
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


int flash_read_test(uint32_t block, uint32_t offset, void *buffer, uint32_t size) {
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

    // Step 3: Read the dummy byte and discard it
    uint8_t dummy_byte;
    spi_read_blocking(SPI_PORT, 0, &dummy_byte, 1);  // Read 1 dummy byte

    spi_read_blocking(SPI_PORT, 0, buffer, size);

    flash_deselect();
    return 0;  // Return 0 on success
}

int flash_write_test(uint32_t block, uint32_t offset, const void *buffer, uint32_t size) {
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
        (uint8_t)((block & 0xFF0000) >> 16), 
        (uint8_t)((block & 0xFF00) >> 8), 
        (uint8_t)(block & 0xFF)
    };
    spi_write_blocking(SPI_PORT, exec_cmd, sizeof(exec_cmd));
    flash_deselect();

    // Wait for the write operation to complete
    flash_wait_for_completion();

    return 0;  // Return 0 on success
}





