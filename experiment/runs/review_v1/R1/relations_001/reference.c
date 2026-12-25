#include <limits.h>
#include <stdint.h>

_Static_assert(CHAR_BIT == 8, "R1 requires 8-bit bytes");
_Static_assert(sizeof(unsigned int) == 4, "R1 requires 32-bit unsigned int");

/* curl 57495c64871d18905a0941db9196ef90bafe9a29, lib/strcase.c lines 31-48, 72-75. */
/* Mapping table to go from lowercase to uppercase for plain ASCII.*/
static const unsigned char touppermap[256] = {
0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21,
22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40,
41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59,
60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78,
79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 65,
66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84,
85, 86, 87, 88, 89, 90, 123, 124, 125, 126, 127, 128, 129, 130, 131, 132, 133,
134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 144, 145, 146, 147, 148, 149,
150, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160, 161, 162, 163, 164, 165,
166, 167, 168, 169, 170, 171, 172, 173, 174, 175, 176, 177, 178, 179, 180, 181,
182, 183, 184, 185, 186, 187, 188, 189, 190, 191, 192, 193, 194, 195, 196, 197,
198, 199, 200, 201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212, 213,
214, 215, 216, 217, 218, 219, 220, 221, 222, 223, 224, 225, 226, 227, 228, 229,
230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240, 241, 242, 243, 244, 245,
246, 247, 248, 249, 250, 251, 252, 253, 254, 255
};
char Curl_raw_toupper(char in)
{
  return (char)touppermap[(unsigned char) in];
}

/* Lua 1ab3208a1fceb12fca8f24ba57d6e13c5bff15e3, lobject.c lines 135-138.
   The function body below is verbatim. Its two lctype.h macros are adapted
   to equivalent ASCII predicates for the registered valid-character domain. */
static int r1_lisdigit(int c) { return c >= '0' && c <= '9'; }
static int r1_ltolower(int c) {
    return (c >= 'A' && c <= 'Z') ? c + ('a' - 'A') : c;
}
#define lisdigit(c) r1_lisdigit(c)
#define ltolower(c) r1_ltolower(c)
int luaO_hexavalue (int c) {
  if (lisdigit(c)) return c - '0';
  else return (ltolower(c) - 'a') + 10;
}

#undef lisdigit
#undef ltolower

/* libuv 8fb9cb919489a48880680a56ecff6a7dfb4504, src/unix/core.c lines 1423-1426. */
int uv_translate_sys_error(int sys_errno) {
  /* If < 0 then it's already a libuv error. */
  return sys_errno <= 0 ? sys_errno : -sys_errno;
}


/* stb 21866938dc8288aec83f31bb02e655a0d3847cd7, stb_image.h lines 2484-2492. */
typedef unsigned char stbi_uc;
#define stbi_inline inline
stbi_inline static stbi_uc stbi__clamp(int x)
{
   // trick to use a single test to catch both cases
   if ((unsigned int) x > 255) {
      if (x < 0) return 0;
      if (x > 255) return 255;
   }
   return (stbi_uc) x;
}

#undef stbi_inline

int reference(int which, int x) {
    switch (which) {
    case 0: return (unsigned char)Curl_raw_toupper((char)x);
    case 1: return luaO_hexavalue(x);
    case 2: return uv_translate_sys_error(x);
    case 3: return (int)stbi__clamp(x);
    default: return 0;
    }
}
