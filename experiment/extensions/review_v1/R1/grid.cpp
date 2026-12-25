// Concrete native and FDULang cross-check for one R1 case/property.
#include "fdulang/frontend.hpp"
#include "fdulang/ir.hpp"
#include "fdulang/runtime.hpp"

#include <algorithm>
#include <array>
#include <fstream>
#include <iostream>
#include <iterator>
#include <set>
#include <sstream>
#include <stdexcept>
#include <streambuf>
#include <string>
#include <vector>

extern "C" int reference(int which, int x);

struct Row : std::streambuf {
    char buf[64];
    std::array<std::string, 8192> tokens;
    Row() {
        for (int x = -4095; x <= 4095; ++x)
            tokens[static_cast<std::size_t>(x + 4095)] = std::to_string(x) + " ";
    }
    void reset(int x, int expected) {
        char* p = buf;
        for (int value : {x, expected}) {
            const auto& token = tokens.at(static_cast<std::size_t>(value + 4095));
            p = std::copy(token.begin(), token.end(), p);
        }
        setg(buf, buf, p);
    }
};

struct Domain {
    int first;
    int last;
};

Domain domain_for(const std::string& name) {
    if (name == "curl") return {0, 127};
    if (name == "lua") return {48, 102};
    if (name == "uv") return {-4095, 4095};
    if (name == "stb") return {-255, 510};
    throw std::invalid_argument("unknown case: " + name);
}

bool in_domain(const std::string& name, int x) {
    if (name == "lua")
        return (x >= 48 && x <= 57) || (x >= 65 && x <= 70) ||
               (x >= 97 && x <= 102);
    return x >= domain_for(name).first && x <= domain_for(name).last;
}

int which_for(const std::string& name) {
    if (name == "curl") return 0;
    if (name == "lua") return 1;
    if (name == "uv") return 2;
    if (name == "stb") return 3;
    throw std::invalid_argument("unknown case: " + name);
}

int witness_for(const std::string& name) {
    if (name == "curl") return 97;
    if (name == "lua") return 65;
    if (name == "uv") return 1;
    if (name == "stb") return 255;
    throw std::invalid_argument("unknown case: " + name);
}

int independent_math(const std::string& name, int x) {
    if (name == "curl") {
        if (x >= 97 && x <= 122) return x - 32;
        return x;
    }
    if (name == "lua") {
        if (x >= 48 && x <= 57) return x - 48;
        if (x >= 65 && x <= 70) return x - 55;
        if (x >= 97 && x <= 102) return x - 87;
    }
    if (name == "uv") return x <= 0 ? x : -x;
    if (name == "stb") {
        if (x < 0) return 0;
        if (x > 255) return 255;
        return x;
    }
    throw std::invalid_argument("unknown case: " + name);
}

bool property_holds(const std::string& name, const std::string& prop, int x, int r) {
    if (name == "curl" && prop == "p1") return r <= x;
    if (name == "curl" && prop == "p2") return r >= x - 32;
    if (name == "curl" && prop == "p3") return x < 97 || x > 122 || r < x;
    if (name == "lua" && prop == "p1") return r <= x - 48;
    if (name == "lua" && prop == "p2") return r >= x - 87;
    if (name == "lua" && prop == "p3") return x < 48 || x > 57 || r == x - 48;
    if (name == "uv" && prop == "p1") return r <= x;
    if (name == "uv" && prop == "p2") return r + x <= 0;
    if (name == "uv" && prop == "p3") return x <= 0 || r + x == 0;
    if (name == "stb" && prop == "p1") return r - x <= 255;
    if (name == "stb" && prop == "p2") return x - r <= 255;
    if (name == "stb" && prop == "p3") return x < 0 || x > 255 || r == x;
    throw std::invalid_argument("unknown property: " + name + "/" + prop);
}

bool property_supports(const std::string& name, const std::string& prop, int x) {
    if (name == "curl" && prop == "p3") return x >= 97 && x <= 122;
    if (name == "lua" && prop == "p3") return x >= 48 && x <= 57;
    if (name == "uv" && prop == "p3") return x > 0;
    if (name == "stb" && prop == "p3") return x >= 0 && x <= 255;
    return true;
}

int main(int argc, char** argv) {
    if (argc != 4) {
        std::cerr << "usage: grid <name> <prop_id> <test.fdulang>\n";
        return 2;
    }
    const std::string name = argv[1];
    const std::string prop = argv[2];
    std::ifstream file(argv[3]);
    if (!file) return 2;
    const std::string source((std::istreambuf_iterator<char>(file)), {});
    const auto cfg = fdulang::lower_to_cfg(fdulang::parse_and_check(argv[3], source));
    std::vector<int> main_sites;
    for (const auto& site : cfg.abort_sites)
        if (cfg.functions.at(static_cast<std::size_t>(site.function)).name == "main")
            main_sites.push_back(site.id);
    if (main_sites.size() != 1) {
        std::cerr << "expected one main Q+ abort, got " << main_sites.size() << '\n';
        return 1;
    }
    const int q_pos = main_sites.front();

    Row row;
    std::istream input(&row);
    const int which = which_for(name);
    const Domain domain = domain_for(name);
    long long checks = 0;
    long long zero_hits = 0;
    long long sum = 0;
    long long support = 0;
    std::set<int> xs;
    std::set<int> rs;
    long long mismatches = 0;

    for (int x = domain.first; x <= domain.last; ++x) {
        if (!in_domain(name, x)) continue;
        const int expected = reference(which, x);
        const int mathematical = independent_math(name, x);
        if (expected != mathematical) {
            ++mismatches;
            std::cerr << "native/math mismatch " << name << " x=" << x
                      << " native=" << expected << " math=" << mathematical << '\n';
            return 1;
        }
        if (!property_holds(name, prop, x, expected)) {
            std::cerr << "native property mismatch " << name << '/' << prop
                      << " x=" << x << " r=" << expected << '\n';
            return 1;
        }
        ++checks;
        support += property_supports(name, prop, x) ? 1 : 0;
        sum += expected;
        xs.insert(x);
        rs.insert(expected);
        row.reset(x, expected);
        input.clear();
        const auto result = fdulang::execute(cfg, input);
        const bool positive = x == witness_for(name);
        const bool ok = positive
            ? result.status == fdulang::ExecutionStatus::Abort && result.abort_id == q_pos
            : result.status == fdulang::ExecutionStatus::Normal && result.code == "main_return";
        if (!ok || row.in_avail() != 1) {
            ++mismatches;
            std::cerr << "Divergence " << name << '/' << prop << " x=" << x
                      << " expected=" << expected << " code=" << result.code
                      << " site=" << result.abort_id << " remaining=" << row.in_avail() << '\n';
            return 1;
        }
        if (positive) ++zero_hits;
    }
    std::cout << "{\"checks\":" << checks
              << ",\"zero_hits\":" << zero_hits
              << ",\"sum\":" << sum
              << ",\"mismatches\":" << mismatches
              << ",\"support\":" << support
              << ",\"distinct_x\":" << xs.size()
              << ",\"distinct_r\":" << rs.size() << "}\n";
    return 0;
}
