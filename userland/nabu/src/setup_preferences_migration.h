/* Remove the old synthetic setup bypass once, before SpringBoard reads it. */
#ifndef NABU_SETUP_PREFERENCES_MIGRATION_H
#define NABU_SETUP_PREFERENCES_MIGRATION_H
#include <stdbool.h>

static bool nabu_setup_needs_migration(bool done, bool forced, bool using_assistant,
                                       bool finished, bool migrated) {
    return done && forced && using_assistant && !finished && !migrated;
}

#ifndef NABU_SETUP_MIGRATION_HOST_TEST
#include <CoreFoundation/CoreFoundation.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdio.h>
#include <errno.h>

static bool nabu_setup_save_data(const char *path, CFDataRef data) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return false;
    const UInt8 *bytes = CFDataGetBytePtr(data);
    CFIndex length = CFDataGetLength(data), at = 0;
    while (at < length) {
        ssize_t n = write(fd, bytes + at, (size_t)(length - at));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { close(fd); unlink(path); return false; }
        at += n;
    }
    bool ok = fsync(fd) == 0;
    close(fd);
    if (!ok) unlink(path);
    return ok;
}

static void nabu_setup_migrate_preferences(void) {
    const char *receipt = "/var/mobile/Library/Preferences/org.nabu.setup-migration-INT340.plist";
    const char *backup = "/var/mobile/Library/Preferences/org.nabu.setup-before-INT340.plist";
    CFStringRef app = CFSTR("com.apple.purplebuddy");
    CFStringRef user = kCFPreferencesCurrentUser, host = kCFPreferencesAnyHost;
    CFPreferencesSynchronize(app, user, host);
    CFDictionaryRef before = CFPreferencesCopyMultiple(NULL, app, user, host);
    if (!before) { fprintf(stderr, "NABU SETUP MIGRATION: preferences unavailable\n"); return; }
    bool done = CFDictionaryGetValue(before, CFSTR("SetupDone")) == kCFBooleanTrue;
    bool forced = CFDictionaryGetValue(before, CFSTR("ForceNoBuddy")) == kCFBooleanTrue;
    CFTypeRef state = CFDictionaryGetValue(before, CFSTR("SetupState"));
    bool using_assistant = state && CFEqual(state, CFSTR("SetupUsingAssistant"));
    bool finished = CFDictionaryGetValue(before, CFSTR("SetupFinishedAllSteps")) == kCFBooleanTrue;
    bool migrated = access(receipt, F_OK) == 0;
    fprintf(stderr, "NABU SETUP MIGRATION: done=%d forced=%d assistant=%d finished=%d receipt=%d\n",
            done, forced, using_assistant, finished, migrated);
    if (!nabu_setup_needs_migration(done, forced, using_assistant, finished, migrated)) {
        CFRelease(before); return;
    }
    CFDataRef saved = CFPropertyListCreateData(NULL, before, kCFPropertyListBinaryFormat_v1_0, 0, NULL);
    bool backed_up = saved && (access(backup, F_OK) == 0 || nabu_setup_save_data(backup, saved));
    if (saved) CFRelease(saved);
    if (!backed_up) {
        fprintf(stderr, "NABU SETUP MIGRATION: backup failed errno=%d; preferences unchanged\n", errno);
        CFRelease(before); return;
    }
    const void *keys[] = {CFSTR("SetupDone"), CFSTR("ForceNoBuddy")};
    const void *values[] = {kCFBooleanFalse, kCFBooleanFalse};
    CFDictionaryRef changes = CFDictionaryCreate(NULL, keys, values, 2,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CFPreferencesSetMultiple(changes, NULL, app, user, host);
    bool synced = CFPreferencesSynchronize(app, user, host);
    CFDictionaryRef after = CFPreferencesCopyMultiple(NULL, app, user, host);
    bool applied = synced && after &&
        CFDictionaryGetValue(after, keys[0]) == kCFBooleanFalse &&
        CFDictionaryGetValue(after, keys[1]) == kCFBooleanFalse;
    bool recorded = false;
    if (applied) {
        CFDataRef record = CFPropertyListCreateData(NULL, changes, kCFPropertyListBinaryFormat_v1_0, 0, NULL);
        recorded = record && nabu_setup_save_data(receipt, record);
        if (record) CFRelease(record);
    }
    fprintf(stderr, "NABU SETUP MIGRATION: applied=%d recorded=%d; native setup must finish normally\n",
            applied, recorded);
    if (after) CFRelease(after);
    CFRelease(changes);
    CFRelease(before);
}
#endif
#endif
