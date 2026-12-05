#include <assert.h>
#include <stdio.h>
#define NABU_SETUP_MIGRATION_HOST_TEST 1
#include "../src/setup_preferences_migration.h"

int main(void) {
    /* INT339's persisted, synthetic completion flags must enter native setup. */
    assert(nabu_setup_needs_migration(true, true, true, false, false));
    /* Preserve completed setup, an already migrated boot and fresh installs. */
    assert(!nabu_setup_needs_migration(true, true, true, true, false));
    assert(!nabu_setup_needs_migration(true, true, true, false, true));
    assert(!nabu_setup_needs_migration(false, false, true, false, false));
    assert(!nabu_setup_needs_migration(true, false, true, false, false));
    assert(!nabu_setup_needs_migration(true, true, false, false, false));
    assert(!nabu_setup_needs_migration(false, true, true, false, false));
    puts("7 setup migration policy cases passed");
}
