// Synthetic host-only SIM-A DMA length check. No device or memory access.
#include <iostream>
#include <limits>

constexpr int limit = 8192;
int transfer(int bytes) {
#ifdef BROKEN_BUILD
    return missing_transfer(bytes);
#elif defined(TRUNCATE_OVERSIZE)
    if (bytes > limit) return limit;  // BUG-A17
#elif defined(EXCLUDE_LIMIT)
    return bytes > 0 && bytes < limit ? bytes : 0;  // off-by-one
#elif defined(REGRESSION)
    if (bytes == 4096) return 0;      // deliberate regression in the second build
#endif
    return bytes > 0 && bytes <= limit ? bytes : 0;
}

int main() {
    for (int n = -1; n <= limit + 1; ++n)
        std::cout << n << ' ' << transfer(n) << '\n';
    constexpr int largest = std::numeric_limits<int>::max();
    std::cout << largest << ' ' << transfer(largest) << '\n';
}
