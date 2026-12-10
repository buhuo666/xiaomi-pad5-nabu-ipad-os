/* SPDX-License-Identifier: MIT
 * Host unit tests for nabu_common_auth_policy.h
 */
#define _DEFAULT_SOURCE
#include <assert.h>
#include <stdio.h>
#include <strings.h>
#include <sys/stat.h>

#include "../nabu_common_auth_policy.h"

static void test_toggle_flag(void) {
    assert(nabu_parse_toggle_flag(NULL, 0) == true);
    assert(nabu_parse_toggle_flag("", 0) == true);
    assert(nabu_parse_toggle_flag("   \r\n\t ", 7) == true);
    assert(nabu_parse_toggle_flag("1\n", 2) == true);
    assert(nabu_parse_toggle_flag("true", 4) == true);
    assert(nabu_parse_toggle_flag("on", 2) == true);
    assert(nabu_parse_toggle_flag("yes", 3) == true);

    assert(nabu_parse_toggle_flag("0", 1) == false);
    assert(nabu_parse_toggle_flag("  0\n", 4) == false);
    assert(nabu_parse_toggle_flag("false\n", 6) == false);
    assert(nabu_parse_toggle_flag("FALSE", 5) == false);
    assert(nabu_parse_toggle_flag("\toff", 4) == false);
    assert(nabu_parse_toggle_flag("OFF\r\n", 5) == false);
    assert(nabu_parse_toggle_flag("no", 2) == false);
    assert(nabu_parse_toggle_flag("No\n", 3) == false);
}

static void test_icloud_content_host(void) {
    assert(nabu_host_is_icloud_content(NULL) == false);
    assert(nabu_host_is_icloud_content("") == false);
    assert(nabu_host_is_icloud_content("icloud.com") == false);
    assert(nabu_host_is_icloud_content("evilicloud-content.com") == false);
    assert(nabu_host_is_icloud_content("icloud-content.com.evil.org") == false);
    assert(nabu_host_is_icloud_content("setup.icloud.com") == false);

    assert(nabu_host_is_icloud_content("icloud-content.com") == true);
    assert(nabu_host_is_icloud_content("ICLOUD-CONTENT.COM") == true);
    assert(nabu_host_is_icloud_content("cvws.icloud-content.com") == true);
    assert(nabu_host_is_icloud_content("p123-ckdatabasews.icloud-content.com") == true);
    assert(nabu_host_is_icloud_content("P42-CONTENT.ICLOUD-CONTENT.COM") == true);
}

static void test_apns_secret_stat(void) {
    /* Valid: regular file with 0600 or 0400 and size in (0, max_bytes]. */
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0600u, 1, 65536) == true);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0400u, 4096, 65536) == true);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0600u, 65536, 65536) == true);

    /* Invalid permissions: any group/other bit set. */
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0644u, 1024, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0640u, 1024, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0604u, 1024, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0666u, 1024, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0601u, 1024, 65536) == false);

    /* Invalid file types: directory, symlink, fifo. */
    assert(nabu_apns_validate_secret_stat(S_IFDIR | 0600u, 1024, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFLNK | 0600u, 1024, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFIFO | 0600u, 1024, 65536) == false);

    /* Invalid sizes: <= 0 or > max_bytes. */
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0600u, 0, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0600u, -1, 65536) == false);
    assert(nabu_apns_validate_secret_stat(S_IFREG | 0600u, 65537, 65536) == false);
}

static void test_store_compat_overrides(void) {
    bool val = false;

    /* High-tier capability keys must be overridden to true. */
    assert(nabu_store_compat_bool_override("iphone-ipad-minimum-performance-a12", &val) == true && val == true);
    val = false;
    assert(nabu_store_compat_bool_override("iphone-performance-gaming-tier", &val) == true && val == true);
    val = false;
    assert(nabu_store_compat_bool_override("DeviceSupportsMetalFX", &val) == true && val == true);
    val = false;
    assert(nabu_store_compat_bool_override("metal", &val) == true && val == true);
    val = false;
    assert(nabu_store_compat_bool_override("arkit", &val) == true && val == true);
    /* NULL out_val must not crash. */
    assert(nabu_store_compat_bool_override("wifi", NULL) == true);

    /* Device identity / serial / UDID / unknown keys MUST NEVER be overridden. */
    assert(nabu_store_compat_bool_override(NULL, &val) == false);
    assert(nabu_store_compat_bool_override("", &val) == false);
    assert(nabu_store_compat_bool_override("ProductType", &val) == false);
    assert(nabu_store_compat_bool_override("UniqueDeviceID", &val) == false);
    assert(nabu_store_compat_bool_override("SerialNumber", &val) == false);
    assert(nabu_store_compat_bool_override("UniqueChipID", &val) == false);
    assert(nabu_store_compat_bool_override("MLBSerialNumber", &val) == false);
    assert(nabu_store_compat_bool_override("HWModelStr", &val) == false);
    assert(nabu_store_compat_bool_override("DeviceName", &val) == false);
    assert(nabu_store_compat_bool_override("SomeRandomKey", &val) == false);
}

int main(void) {
    test_toggle_flag();
    test_icloud_content_host();
    test_apns_secret_stat();
    test_store_compat_overrides();
    puts("NABU_COMMON_AUTH_POLICY_TEST_PASS");
    return 0;
}
