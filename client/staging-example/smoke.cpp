#include <acl/acl.h>

#include <array>
#include <cstdio>
#include <cstdlib>
#include <fstream>

void Check(aclError status, const char *operation)
{
    if (status != ACL_SUCCESS) {
        std::fprintf(stderr, "%s failed with ACL error %d\n", operation, status);
        std::exit(EXIT_FAILURE);
    }
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        return EXIT_FAILURE;
    }

    constexpr int deviceId = 0;
    std::array<char, 4096> output{};
    void *deviceBuffer = nullptr;
    Check(aclInit(nullptr), "aclInit");
    Check(aclrtSetDevice(deviceId), "aclrtSetDevice");
    Check(aclrtMalloc(&deviceBuffer, output.size(), ACL_MEM_MALLOC_NORMAL_ONLY), "aclrtMalloc");
    Check(aclrtMemset(deviceBuffer, output.size(), 0x5a, output.size()), "aclrtMemset");
    Check(aclrtMemcpy(output.data(), output.size(), deviceBuffer, output.size(),
                     ACL_MEMCPY_DEVICE_TO_HOST), "aclrtMemcpy");
    Check(aclrtFree(deviceBuffer), "aclrtFree");
    Check(aclrtResetDevice(deviceId), "aclrtResetDevice");
    Check(aclFinalize(), "aclFinalize");

    std::ofstream result(argv[1], std::ios::binary);
    result.write(output.data(), output.size());
    result.close();
    return result ? EXIT_SUCCESS : EXIT_FAILURE;
}
