#pragma once
#include "fdulang/octagon.hpp"
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <map>
#include <set>
#include <string>
#include <vector>

namespace e2 {
using namespace fdulang;

struct Candidate {
    bool found = false;
    int sub = -1, add = -1, z = -1, h = -1, temp = -1;
    std::string reason;
};

inline bool writes(const Node& n, int var) {
    return n.target == var && (n.kind == NodeKind::Copy || n.kind == NodeKind::Add ||
        n.kind == NodeKind::Sub || n.kind == NodeKind::Neg || n.kind == NodeKind::Input ||
        n.kind == NodeKind::Call);
}

inline std::vector<std::vector<int>> predecessors(const FunctionCfg& cfg) {
    std::vector<std::vector<int>> p(cfg.nodes.size());
    for (const auto& n : cfg.nodes) {
        if (n.next >= 0) p.at(n.next).push_back(n.id);
        if (n.true_target >= 0) p.at(n.true_target).push_back(n.id);
        if (n.false_target >= 0) p.at(n.false_target).push_back(n.id);
    }
    return p;
}

inline bool unique_prev(const std::vector<std::vector<int>>& p, int n, int& out) {
    if (n < 0 || static_cast<std::size_t>(n) >= p.size() || p[n].size() != 1) return false;
    out = p[n][0];
    return true;
}

inline bool backward_def(const FunctionCfg& cfg, const std::vector<std::vector<int>>& pred,
                         int start, int wanted, int& source, int& def, std::string& reason) {
    int current = start;
    std::set<int> seen;
    for (int steps = 0; steps < 32; ++steps) {
        if (!seen.insert(current).second) { reason = "cycle_in_definition_chain"; return false; }
        int prev = -1;
        if (!unique_prev(pred, current, prev)) { reason = "non_unique_predecessor"; return false; }
        const auto& n = cfg.nodes.at(prev);
        if (n.kind == NodeKind::Nop) {
            if (std::find(n.forget.begin(), n.forget.end(), wanted) != n.forget.end()) {
                reason = "relevant_forget_in_definition_chain"; return false;
            }
            current = prev; continue;
        }
        if (n.kind == NodeKind::Copy && n.target == wanted && !n.left.is_constant) {
            wanted = n.left.variable;
            current = prev;
            continue;
        }
        if (n.kind == NodeKind::Add && n.target == wanted) {
            source = wanted;
            def = prev;
            return true;
        }
        if (writes(n, wanted)) { reason = "redefined_before_use"; return false; }
        current = prev;
    }
    reason = "definition_chain_too_long";
    return false;
}

inline Candidate find_candidate(const FunctionCfg& cfg, int sub_id,
                                const std::vector<std::vector<int>>& pred) {
    Candidate c; c.sub = sub_id;
    const auto& sub = cfg.nodes.at(sub_id);
    if (sub.kind != NodeKind::Sub || sub.left.is_constant || sub.right.is_constant) {
        c.reason = "not_binary_variable_sub"; return c;
    }
    c.z = sub.right.variable; c.h = sub.left.variable;
    int add_source = -1, add_id = -1;
    std::string why;
    if (!backward_def(cfg, pred, sub_id, c.h, add_source, add_id, why)) {
        c.reason = why; return c;
    }
    const auto& add = cfg.nodes.at(add_id);
    if (add.kind != NodeKind::Add || add.left.is_constant || add.right.is_constant ||
        add.left.variable != c.z || add.right.variable != c.z) {
        c.reason = "not_duplicate_add_of_sub_rhs"; return c;
    }
    c.add = add_id; c.temp = add.target;
    // Ensure the unique predecessor path from add to sub contains no branch/call
    // and no write to z. Nop cleanup and unrelated temporary definitions remain allowed.
    int cur = add_id;
    std::set<int> seen;
    while (cur != sub_id) {
        if (!seen.insert(cur).second) { c.reason = "cycle_between_add_and_sub"; return c; }
        const auto& n = cfg.nodes.at(cur);
        if (std::find(n.forget.begin(), n.forget.end(), c.z) != n.forget.end() ||
            std::find(n.forget.begin(), n.forget.end(), c.h) != n.forget.end()) {
            c.reason = "relevant_forget_between_add_and_sub"; return c;
        }
        if (n.kind == NodeKind::Branch || n.kind == NodeKind::Call || n.kind == NodeKind::Return ||
            n.kind == NodeKind::Abort || n.kind == NodeKind::Halt) {
            c.reason = "nonlinear_or_effectful_path"; return c;
        }
        if (cur != add_id && writes(n, c.z)) { c.reason = "rhs_redefined_before_sub"; return c; }
        if (n.next < 0) { c.reason = "broken_forward_path"; return c; }
        int next = n.next;
        int unique = -1;
        if (!unique_prev(pred, next, unique) || unique != cur) {
            c.reason = "non_unique_successor_path"; return c;
        }
        cur = next;
    }
    c.found = true;
    c.reason = "matched";
    return c;
}

inline bool safe_double(const Interval& z) {
    const auto lo = z.lower * static_cast<std::int64_t>(2);
    const auto hi = z.upper * static_cast<std::int64_t>(2);
    return lo >= integer_min && hi <= integer_max;
}

inline std::string difference_relation(const OctagonState& state, int x, int y) {
    if (state.is_bottom()) return "bottom";
    const auto hi = state.difference_bound(2 * static_cast<std::size_t>(x),
                                           2 * static_cast<std::size_t>(y));
    const auto lo = state.difference_bound(2 * static_cast<std::size_t>(y),
                                           2 * static_cast<std::size_t>(x));
    if (hi.infinite || lo.infinite) return "unbounded";
    return "[" + std::to_string(-lo.value) + "," + std::to_string(hi.value) + "]";
}

inline std::string guard_relation(const OctagonState& state, const Node& n) {
    if (!n.condition.valid || n.condition.coefficients.size() != 2) return "unavailable";
    auto it = n.condition.coefficients.begin();
    const auto a = *it++, b = *it;
    if ((a.second != 1 && a.second != -1) || (b.second != 1 && b.second != -1))
        return "unavailable";
    const auto u = 2 * static_cast<std::size_t>(a.first) + (a.second < 0 ? 1 : 0);
    const auto v = 2 * static_cast<std::size_t>(b.first) + (b.second > 0 ? 1 : 0);
    const auto hi = state.difference_bound(u, v);
    const auto lo = state.difference_bound(v, u);
    if (hi.infinite || lo.infinite) return "unbounded";
    return "[" + std::to_string(-lo.value) + "," + std::to_string(hi.value) + "]";
}

template <class ContextList>
inline void emit_guard_events(const ProgramCfg& p, const ContextList& contexts) {
    for (const auto& c : contexts) {
        const auto& cfg = p.functions.at(c->function);
        for (const auto& n : cfg.nodes) {
            const auto* state = dynamic_cast<const OctagonState*>(c->states.at(n.id).get());
            if (!state || state->is_bottom()) continue;
            if (n.kind != NodeKind::Branch || !n.condition.valid || n.condition.coefficients.size()!=2) continue;
            std::cerr << "{\"event\":\"guard\",\"function\":\"" << cfg.name
                      << "\",\"calls\":[";
            for (std::size_t i = 0; i < c->calls.size(); ++i) {
                if (i) std::cerr << ',';
                std::cerr << c->calls[i];
            }
            std::cerr << "],\"node\":" << n.id << ",\"true_bottom\":";
            auto branch = state->clone(); branch->assume(n, true);
            std::cerr << (branch->is_bottom()?"true":"false") << ",\"relation\":\"";
            std::cerr << guard_relation(*state, n) << "\"}\n";
        }
    }
}
}
