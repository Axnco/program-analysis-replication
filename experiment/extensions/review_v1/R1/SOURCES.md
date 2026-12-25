# R1 固定源码登记

本目录保存四个候选的固定上游文件。`sources.py` 只从这些快照提取函数体，编译原生参考函数和 `grid.cpp`。`grid.cpp` 不运行静态分析，也不生成 AB 组合。

## curl

- 项目与提交：[curl/curl `57495c64871d18905a0941db9196ef90bafe9a29`](https://github.com/curl/curl/tree/57495c64871d18905a0941db9196ef90bafe9a29)
- 函数：`lib/strcase.c:72-75` 的 `Curl_raw_toupper`
- 伴随表：同文件 `31-48` 的 `touppermap`
- 本地快照：`upstream/curl/strcase.c`
- 文件 SHA-256：`bffeded001b589634623afecb484f7eb874e86ecf8be51f69d615ec48b5460d0`
- 许可：curl license，原始许可文件为 `upstream/curl/COPYING`，SHA-256 为 `e18f1989333b70044b2adfb7dc2f905d0119dbdcac3bc9f4bc9d540e3a29de5b`
- 输入域：`x=0..127`。这覆盖 ASCII 7 位值并排除普通 `char` 符号差异。
- 原生调用点：`strcase.c:95,122,131,155`。移植外壳直接暴露 `Curl_raw_toupper`，不把这些字符串调用图带入实验。
- 性质：`r<=x`、`r>=x-32`、`97<=x<=122 => r<x`。

## Lua

- 项目与提交：[lua/lua `1ab3208a1fceb12fca8f24ba57d6e13c5bff15e3`](https://github.com/lua/lua/tree/1ab3208a1fceb12fca8f24ba57d6e13c5bff15e3)
- 函数：[`lobject.c:135-138`](https://github.com/lua/lua/blob/1ab3208a1fceb12fca8f24ba57d6e13c5bff15e3/lobject.c#L135-L138) 的 `luaO_hexavalue`
- 依赖核对：`lctype.h:19-97`，本地文件 `upstream/lua/lctype.h`，SHA-256 为 `c800311872ecba642f6d013b290eda83ba6cd8df8061e25cdca1dd4adcbed8b5`
- 本地函数快照：`upstream/lua/lobject.c`，SHA-256 为 `7a9748e38c52e45bc468cae74ccea08b98f8c53a523c1b0f9a117e5cf162c921`
- 许可：MIT，许可声明位于 `upstream/lua/lua.h` 末尾。`lua.h` SHA-256 为 `341014ee8b49570fc01c1fb2afc6a7decc853525636c74e7a6a9507a933aa62e`
- 输入域：有效十六进制 ASCII `48..57,65..70,97..102`。
- 原生调用点：`lobject.c:187` 和 `286`。函数体按原始四行提取。由于完整 Lua ctype 表需要 Lua 运行时对象，适配层只替换 `lisdigit` 和 `ltolower` 两个宏。对登记的有效 ASCII 域，适配分别等价于十进制数字判断和 ASCII 大写转小写，未改变函数体。
- 性质：`r<=x-48`、`r>=x-87`、`48<=x<=57 => r==x-48`。

## libuv

- 项目与提交：[libuv/libuv `8fb9cb919489a48880680a56ecff6a7dfb4504`](https://github.com/libuv/libuv/tree/8fb9cb919489a48880680a56ecff6a7dfb4504)，对应 `v1.50.0` 标签解引用提交。
- 函数：[`src/unix/core.c:1423-1426`](https://github.com/libuv/libuv/blob/8fb9cb919489a48880680a56ecff6a7dfb4504/src/unix/core.c#L1423-L1426) 的 `uv_translate_sys_error`
- 本地函数快照：`upstream/uv/core.c`，SHA-256 为 `51f787d903487bdc30859dacf41c35053da68528bf09cf8109c61663e4f11183`
- 依赖核对：`upstream/uv/errno.h`，SHA-256 为 `4242edf790e4569ef349026ab4c6e31093334ee5fc02b16ed7a0d9fbacdffd16`。保留 `uv-common.c`，SHA-256 为 `c311e17ae0f891c9eba52626adf9ea33a91b7459654eb1c20e56c24d30d6b446`。
- 许可：MIT，原始许可文件 `upstream/uv/LICENSE`，SHA-256 为 `16de0c32b265cb7d46a6d3bd614f259dd4d693a5e26b3407b04aae8d73041f0c`
- 输入域：`-4095..4095`。
- 原生调用点：Unix 测试 `test/test-error.c:72-79`，本地快照 SHA-256 为 `5acc81f33be87d3f905dabd85b742f8d86eefc8a57966822a98beb07e802e59f`。这些调用覆盖正系统错误、已经是负值的 libuv 错误和零。未把 Windows 分支或 Node 调用计入 Unix 原生调用。
- 性质：`r<=x`、`r+x<=0`、`x>0 => r+x==0`。

## stb

- 项目与提交：[nothings/stb `21866938dc8288aec83f31bb02e655a0d3847cd7`](https://github.com/nothings/stb/tree/21866938dc8288aec83f31bb02e655a0d3847cd7)
- 函数：[`stb_image.h:2484-2492`](https://github.com/nothings/stb/blob/21866938dc8288aec83f31bb02e655a0d3847cd7/stb_image.h#L2484-L2492) 的 `stbi__clamp`
- 本地快照：`upstream/stb/stb_image.h`
- 文件 SHA-256：`dfc2aadda6295f67f677587773f25e5bf8c8ad427ed0db7c518525c91e72e020`
- 许可：MIT 或 Unlicense，声明位于该文件末尾。
- 输入域：`-255..510`，覆盖两个饱和段和完整线性段。
- 原生调用点：`stb_image.h:2583-2590` 的 JPEG IDCT 输出路径。移植保留原始 `unsigned int` 判断，并用 32 位宽度静态断言固定 C 语义。
- 性质：`r-x<=255`、`x-r<=255`、`0<=x<=255 => r==x`。

## 具体核验接口

```text
sources.py.prepare(out: Path)
grid <name> <prop_id> <test.fdulang>
```

`grid` 对每个登记域逐点执行以下检查：原生 C 返回值、独立数学实现、性质真值、FDULang 返回值比较、唯一 `main` Q+ 位置、非见证路径的 `main_return`、见证路径的 Q+ abort，以及两个输入 token 的完整消费。输出包含 `checks`、`zero_hits`、`sum`、`mismatches`、`support`、`distinct_x` 和 `distinct_r`。
