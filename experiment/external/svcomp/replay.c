// Bind nondeterministic input to an explicit sequence and report reach_error.
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
_Static_assert(UCHAR_MAX == 255 && UINT_MAX == 4294967295U, "unexpected widths");
#define __assert_fail observed_failure
#define main original_main
#include CASE_FILE
#undef main

static unsigned reads;
unsigned char __VERIFIER_nondet_uchar(void) {
    int value;
    if (scanf("%d", &value) != 1 || value < 0 || value > 255) exit(64);
    ++reads;
    return (unsigned char)value;
}
_Noreturn void observed_failure(const char *expr, const char *file,
                                unsigned int line, const char *function) {
    (void)expr; (void)file; (void)line; (void)function;
    printf("reach_error %u\n", reads);
    exit(1);
}
int main(void) {
    int result = original_main();
    if (result != 0) return 65;
    printf("normal %u\n", reads);
    return 0;
}
