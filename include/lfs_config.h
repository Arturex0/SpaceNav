#ifndef LFS_CONFIG_H
#define LFS_CONFIG_H

#include "lfs.h"

// Define the block device parameters
#define LFS_LOOKAHEAD_SIZE  16
#define LFS_BLOCK_CYCLES    1000

#define MAX_CSV_LINE_LENGTH 512

// Declare LittleFS instance
extern lfs_t lfs;
extern lfs_file_t file;

// Configuration of the filesystem
extern const struct lfs_config cfg;

// Function prototypes
int fs_mount();
void fs_unmount();
void test_boot();


// void log_init();
void log_sensor_data();
int lfs_ls(const char *path);
void file_read();
void file_write(int size);
void file_append(int size);
void fs_format();
void file_read_buff();

#endif // LFS_CONFIG_H
