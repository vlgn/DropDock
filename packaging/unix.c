#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif

int main(void) {
    char path[PATH_MAX];
#ifdef __APPLE__
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) != 0) return 1;
#else
    if (!realpath("/proc/self/exe", path)) return 1;
#endif
    char *slash = strrchr(path, '/');
    if (!slash) return 1;
    *slash = 0;
    if (chdir(path) != 0) return 1;
#ifdef __APPLE__
    if (chdir("../Resources") != 0) return 1;
#endif
    const char *python = "./runtime/bin/python3.14";
    execl(python, python, "-E", "-s", "-B", "app/dropdock.py", (char *)NULL);
    perror("DropDock");
    return 1;
}
