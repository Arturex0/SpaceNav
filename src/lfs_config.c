#include <stdio.h>
#define LFS_DEBUG(fmt, ...) printf("lfs debug: " fmt "\n", ##__VA_ARGS__)
#define LFS_WARN(fmt, ...)  printf("lfs warn: " fmt "\n", ##__VA_ARGS__)
#define LFS_ERROR(fmt, ...) printf("lfs error: " fmt "\n", ##__VA_ARGS__)
#include "flash_driver.h"
#include "lfs.h"
#include "lfs_config.h"
#include "utils.h"

// variables used by the filesystem
lfs_t lfs;
lfs_file_t file;


// configuration of the filesystem is provided by this struct
const struct lfs_config cfg = {
    // block device operations
    .read  = flash_read_lfs,
    .prog  = flash_write_lfs,
    .erase = flash_erase_lfs,
    .sync  = flash_sync_lfs,

    // block device configuration
    .read_size = 256,
    .prog_size = 256,
    .block_size = W25N_BLOCK_SIZE,
    .block_count = W25N_BLOCK_COUNT,
    .cache_size = W25N_PAGE_SIZE,
    .lookahead_size = LFS_LOOKAHEAD_SIZE,
    .block_cycles = LFS_BLOCK_CYCLES,
};



void fs_format(){
    lfs_format(&lfs, &cfg);
}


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



// void log_init() {
//     char filename[32];
//     int file_num = 0;
//     int err;
    
//     // Loop to find an available file name
//     while (1) {
//         // Create a file name with the current number
//         snprintf(filename, sizeof(filename), "flight_log-%d.csv", file_num);

//         // Try to open the file in read mode to check if it exists
//         err = lfs_file_open(&lfs, &file, filename, LFS_O_RDONLY);
        
//         if (err < 0) {
//             // File doesn't exist, so break the loop and use this file name
//             break;
//         }

//         // Close the file if it exists and increment the number
//         lfs_file_close(&lfs, &file);
//         file_num++;
//     }

//     // Now open the file in write/append mode (LFS_O_WRONLY | LFS_O_CREAT | LFS_O_APPEND)
//     err = lfs_file_open(&lfs, &file, filename, LFS_O_WRONLY | LFS_O_CREAT | LFS_O_APPEND);
//     if (err < 0) {
//         printf("Error opening file: %d\n", err);
//     } else {
//         printf("Logging to file: %s\n", filename);
//     }
// }

#define MAX_LINES_BEFORE_SYNC 100  // Sync after every 100 lines

int line_counter = 0;  // Global or static counter for tracking lines written

void log_sensor_data() {
    char csv_line[MAX_CSV_LINE_LENGTH];

    // Convert sensor data to CSV format
    sensor_data_to_csv(&sensor_data, csv_line);

    printf("CSV line: ");
    printf("%s\n\n\n", csv_line);

    // Write the CSV line to the file
    int err = lfs_file_write(&lfs, &file, csv_line, strlen(csv_line));
    if (err < 0) {
        printf("Error writing to file: %d\n", err);
    }

    // Increment line counter
    line_counter++;

    // Sync every MAX_LINES_BEFORE_SYNC lines
    if (line_counter >= MAX_LINES_BEFORE_SYNC) {
        err = lfs_file_sync(&lfs, &file);
        if (err < 0) {
            printf("Error syncing file: %d\n", err);
        }
        // Reset line counter
        line_counter = 0;
    }
}




int lfs_ls(const char *path) {
    lfs_dir_t dir;
    int err = lfs_dir_open(&lfs, &dir, path);
    if (err) {
        return err;
    }

    struct lfs_info info;
    while (true) {
        int res = lfs_dir_read(&lfs, &dir, &info);
        if (res < 0) {
            return res;
        }

        if (res == 0) {
            break;
        }

        switch (info.type) {
            case LFS_TYPE_REG: printf("reg "); break;
            case LFS_TYPE_DIR: printf("dir "); break;
            default:           printf("?   "); break;
        }

        static const char *prefixes[] = {"", "K", "M", "G"};
        for (int i = sizeof(prefixes)/sizeof(prefixes[0])-1; i >= 0; i--) {
            if (info.size >= (1 << 10*i)-1) {
                printf("%*u%sB ", 4-(i != 0), info.size >> 10*i, prefixes[i]);
                break;
            }
        }

        printf("%s\n", info.name);
    }

    err = lfs_dir_close(&lfs, &dir);
    if (err) {
        return err;
    }

    return 0;
}




void file_read(){


    char read_buf[2048];

    lfs_file_open(&lfs, &file, "flight_log-0.csv", LFS_O_RDWR);
    lfs_file_read(&lfs, &file, &read_buf, sizeof(read_buf));
     // print the boot count
    printf("contents: %s\n", read_buf);

}

void file_read_buff() {
    char read_buf[2048];
    int bytes_read;
    
    lfs_file_open(&lfs, &file, "flight_log-0.csv", LFS_O_RDONLY);  // Open the file for reading
    
    // Loop to read and print the file contents
    while ((bytes_read = lfs_file_read(&lfs, &file, read_buf, sizeof(read_buf))) > 0) {
        // Print only the number of bytes read, not the entire buffer
        fwrite(read_buf, 1, bytes_read, stdout);
    }
    
    // Close the file after reading
    lfs_file_close(&lfs, &file);
}



#include "lfs.h"

#define BUFFER_SIZE_L 10240  // Predefined size for the buffer

void file_write(int size) {
    lfs_file_t file;
    
    // Ensure size does not exceed the buffer size
    if (size > BUFFER_SIZE_L) {
        printf("Error: size exceeds buffer limit of %d bytes\n", BUFFER_SIZE_L);
        return;
    }

    // Open the file with write access, create it if it doesn't exist
    int err = lfs_file_open(&lfs, &file, "myfile4.txt", LFS_O_WRONLY | LFS_O_CREAT);
    if (err < 0) {
        printf("Error opening file\n");
        return;
    }

    // Predefined buffer of 1024 bytes filled with 'A'
    char buffer[BUFFER_SIZE_L];
    memset(buffer, 'A', size); // Fill the buffer with 'A', but only up to 'size' bytes

    // Write the buffer to the file
    lfs_file_write(&lfs, &file, buffer, size);

    // Close the file to finalize the write operation
    lfs_file_close(&lfs, &file);

    printf("File written with %d bytes of 'A'\n", size);
}



void file_append(int size) {
    lfs_file_t file;
    
    // Ensure size does not exceed the buffer size
    if (size > BUFFER_SIZE_L) {
        printf("Error: size exceeds buffer limit of %d bytes\n", BUFFER_SIZE_L);
        return;
    }

    // Open the file with write and append access, create it if it doesn't exist
    int err = lfs_file_open(&lfs, &file, "myfile10.txt", LFS_O_WRONLY | LFS_O_CREAT | LFS_O_APPEND);
    if (err < 0) {
        printf("Error opening file\n");
        return;
    }

    // Predefined buffer of 1024 bytes filled with 'A'
    char buffer[BUFFER_SIZE_L];
    memset(buffer, 'A', size); // Fill the buffer with 'A', but only up to 'size' bytes

    // Write the buffer to the file
    lfs_file_write(&lfs, &file, buffer, size);

    // Close the file to finalize the append operation
    lfs_file_close(&lfs, &file);

    printf("File appended with %d bytes of 'A'\n", size);
}






