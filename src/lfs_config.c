#include "lfs.h"
#include "flash_driver.h"
#include "lfs_config.h"

// variables used by the filesystem
lfs_t lfs;
lfs_file_t file;


// configuration of the filesystem is provided by this struct
const struct lfs_config cfg = {
    // block device operations
    .read  = flash_read,
    .prog  = flash_write,
    .erase = flash_erase,
    .sync  = flash_sync,

    // block device configuration
    .read_size = W25N_PAGE_SIZE,
    .prog_size = W25N_PAGE_SIZE,
    .block_size = W25N_BLOCK_SIZE,
    .block_count = W25N_BLOCK_COUNT,
    .cache_size = W25N_PAGE_SIZE,
    .lookahead_size = LFS_LOOKAHEAD_SIZE,
    .block_cycles = LFS_BLOCK_CYCLES,
};


// Initialize LittleFS
int fs_mount(void) {

    // Try to mount the filesystem
    int err = lfs_mount(&lfs, &cfg);
    
    if (err) {
        printf("LittleFS mount error %d\n", err);
        printf("Formatting filesystem...\n");

        // Format the filesystem if mounting fails
        err = lfs_format(&lfs, &cfg);
        if (err) {
            printf("LittleFS format error %d\n", err);
            return err;
        }

        // Try mounting again after formatting
        err = lfs_mount(&lfs, &cfg);
        if (err) {
            printf("LittleFS mount error after format %d\n", err);
            return err;
        }
    }

    printf("LittleFS mounted successfully.\n");
    return 0;
}

// Unmount LittleFS
void fs_unmount() {
    lfs_unmount(&lfs);
}



void test_boot(){
    // read current count
    uint32_t boot_count = 0;
    lfs_file_open(&lfs, &file, "boot_count", LFS_O_RDWR | LFS_O_CREAT);
    lfs_file_read(&lfs, &file, &boot_count, sizeof(boot_count));

    // update boot count
    boot_count += 1;
    lfs_file_rewind(&lfs, &file);
    lfs_file_write(&lfs, &file, &boot_count, sizeof(boot_count));

    // remember the storage is not updated until the file is closed successfully
    lfs_file_close(&lfs, &file);

    // release any resources we were using
    lfs_unmount(&lfs);

    // print the boot count
    printf("boot_count: %d\n", boot_count);
}