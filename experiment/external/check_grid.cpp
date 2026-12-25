// Test driver only. The parser, CFG lowering and execute() are the unmodified
// course implementation. The numerical references are compiled separately as C.
#include "fdulang/frontend.hpp"
#include "fdulang/ir.hpp"
#include "fdulang/runtime.hpp"
#include <algorithm>
#include <array>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <streambuf>
#include <string>
extern "C" int reference(int, int, int, int);

struct Row : std::streambuf {
    // Four space-terminated integer tokens. Reuse storage across all executions.
    char buf[16];
    std::array<std::string,256> token;
    Row() {
        for (int x=0; x<256; ++x) token[x] = std::to_string(x) + " ";
    }
    void reset(int a, int b, int c, int expected) {
        char* p = buf;
        for (int x : {a,b,c,expected}) {
            auto& s = token.at(x);
            p = std::copy(s.begin(), s.end(), p);
        }
        setg(buf, buf, p);
    }
};

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    int which = std::stoi(argv[1]);
    if (which < 0 || which > 2) return 2;
    std::ifstream file(argv[2]);
    std::string source((std::istreambuf_iterator<char>(file)), {});
    auto cfg = fdulang::lower_to_cfg(fdulang::parse_and_check(argv[2], source));
    // First abort is the differential check, last is the positive monitor.
    auto positive = int(cfg.abort_sites.size());
    Row row;
    std::istream input(&row);
    long long checks=0, hits=0, sum=0;
    for (int a=0; a<256; ++a) for (int b=0; b<256; ++b) for (int c=0; c<256; ++c) {
        const int ref = reference(which, a, b, c);
        if (ref<0 || ref>255) throw std::runtime_error("C result outside [0,255]");
        row.reset(a,b,c,ref);
        input.clear();
        const auto res = fdulang::execute(cfg,input);
        bool ok = ref==0 ? res.status==fdulang::ExecutionStatus::Abort && res.abort_id==positive
                         : res.status==fdulang::ExecutionStatus::Normal && res.code=="main_return";
        // Require consumption of all four tokens, including the oracle input.
        if (!ok || row.in_avail()!=1) {
            std::cerr << "Divergence " << a << ' ' << b << ' ' << c << " C=" << ref
                      << " FDULang=" << res.code << " site=" << res.abort_id << '\n';
            return 1;
        }
        ++checks;
        hits += ref==0;
        sum += ref;
    }
    std::cout << "{\"checks\":" << checks << ",\"zero_hits\":" << hits
              << ",\"sum\":" << sum << "}\n";
}
