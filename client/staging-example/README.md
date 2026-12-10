# staging 最小可运行示例

这是一个**可以直接提交到池里跑通**的最小 910B4 示例，不是只有空壳脚本。
它会在设备上写 4096 字节、读回、校验并输出 `verified.txt`。

```text
activate-cann.sh  激活 CANN 环境
smoke.cpp         最小 AscendCL 程序
build.sh          用 g++ 编译 smoke
run_npu.sh        在 NPU 上运行，输出到 $B4_ARTIFACTS/device-output.bin
verify.sh         校验输出并写 $B4_ARTIFACTS/verified.txt
```

## 直接运行

```bash
cp -a client/staging-example ./staging
python3 client/b4pool_http.py submit smoke-001 ./staging \
  --build-sec 300 --npu-sec 120
python3 client/b4pool_http.py job smoke-001
python3 client/b4pool_http.py fetch smoke-001 artifacts/smoke-001.tar.gz
mkdir -p artifacts/smoke-001
tar -xzf artifacts/smoke-001.tar.gz -C artifacts/smoke-001
cat artifacts/smoke-001/verified.txt
```

期望：

```text
PASS: 4096 bytes from device memory
```

## 换成你的项目

池只要求三段式：

```text
build.sh    可选；编译
run_npu.sh  必需；在 NPU 上运行
verify.sh   可选；校验输出
```

约定：

- 池会把整个 `staging/` 上传到远程 Notebook；
- 先执行 `build.sh`（如果有），再执行 `run_npu.sh`，最后执行 `verify.sh`；
- 脚本在远程 bash 中运行，工作目录是 staging 根目录；
- 产物写到 `$B4_ARTIFACTS`；
- `verify.sh` 应把 PASS/FAIL 写进 `$B4_ARTIFACTS/verified.txt`，失败返回非零。

你可以：

- 保留 `build.sh` 的 g++ 方式，替换 `smoke.cpp`；
- 或改成 CMake：在 `build.sh` 里 `cmake -S . -B build-npu`，在 `run_npu.sh`
  里运行 `build-npu/your_binary`；
- 或改成 Python：把 `run_npu.sh` 换成 `python3 your_job.py`。

只要最终能产出 `$B4_ARTIFACTS/verified.txt`，池就能收集结果。
