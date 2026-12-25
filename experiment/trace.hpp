#pragma once
#include "fdulang/octagon.hpp"
#include <iostream>

// Compiled only into the diagnostic builds. All reads occur after convergence.
// One short JSON object per line on stderr, independent of the normal CLI JSON.
namespace experiment {
using namespace fdulang;

// Only refine the proven shape "fn calc(v) { return v +/- c; }" (or c-v).
// Re-evaluate in the caller's original state, without creating or deleting calls.
inline bool bind_affine(const FunctionCfg& cfg, const Node& call, AbstractState& out) {
    if (cfg.name != "calc" || cfg.parameters.size()!=1 || call.arguments.size()!=1 ||
        !dynamic_cast<OctagonState*>(&out)) return false;
    const auto arg = call.arguments.front();
    if (arg.is_constant || arg.variable == call.target) return false;
    const auto& entry = cfg.nodes.at(cfg.entry);
    if (entry.kind != NodeKind::Entry || entry.next < 0) return false;
    const auto& op = cfg.nodes.at(entry.next);
    if ((op.kind!=NodeKind::Add && op.kind!=NodeKind::Sub) ||
        op.left.is_constant==op.right.is_constant || op.next < 0) return false;
    const auto& ret = cfg.nodes.at(op.next);
    if (ret.kind!=NodeKind::Return || ret.left.is_constant ||
        ret.left.variable!=op.target || !cfg.variables.at(op.target).temporary) return false;
    auto left = op.left, right = op.right;
    auto& formal = left.is_constant ? right : left;
    if (formal.variable != cfg.parameters.front()) return false;
    formal = arg;
    out.assign(call.target,op.kind,left,right);
    return true;
}

inline void interval_json(const Interval& i) {
    std::cerr << '[' << i.lower << ',' << i.upper << ']';
}

template <class ContextList>
void trace(const ProgramCfg& p, const ContextList& contexts) {
    for (const auto& c : contexts) {
        const auto& cfg = p.functions.at(c->function);
        if (cfg.name!="probe" && cfg.name!="check" && cfg.name!="calc" && cfg.name!="choose") continue;
        for (const auto& n : cfg.nodes) {
            const auto* state = dynamic_cast<const OctagonState*>(c->states.at(n.id).get());
            if (!state || state->is_bottom()) continue;
            const bool guard = n.kind==NodeKind::Branch && n.condition.valid && n.condition.coefficients.size()==2;
            const bool ydef = n.kind==NodeKind::Copy && cfg.variables.at(n.target).name=="y";
            const bool call = n.kind==NodeKind::Call;
            if (n.kind!=NodeKind::Entry && !guard && !ydef && !call) continue;
            std::cerr << "{\"function\":\"" << cfg.name << "\",\"calls\":[";
            for (std::size_t i=0;i<c->calls.size();++i) {
                if (i) std::cerr << ',';
                std::cerr << c->calls[i];
            }
            std::cerr << "],\"node\":" << n.id << ",\"event\":\""
                      << (guard?"guard":ydef?"assign_y":call?"call":"entry") << "\",\"vars\":{";
            bool comma=false;
            for (std::size_t j=0;j<cfg.variables.size();++j) {
                const auto& var=cfg.variables[j];
                if (var.temporary) continue;
                auto v=state->value(static_cast<int>(j));
                if (v.lower==integer_min && v.upper==integer_max) continue;
                if (comma) std::cerr << ',';
                comma=true;
                std::cerr << '"' << var.name << "\":";
                interval_json(v);
            }
            std::cerr << '}';
            if (guard) {
                // If R = sx*x + sy*y, upper(R) = DBM[sx*x,-sy*y].
                auto it=n.condition.coefficients.begin();
                const auto a=*it++, b=*it;
                if ((a.second==1 || a.second==-1) && (b.second==1 || b.second==-1)) {
                    auto u=2*a.first+(a.second<0), v=2*b.first+(b.second>0);
                    const auto hi=state->difference_bound(u,v), lo=state->difference_bound(v,u);
                    if (!hi.infinite && !lo.infinite)
                        std::cerr << ",\"relation\":[" << -lo.value << ',' << hi.value << ']';
                }
                const auto branch=state->clone();
                branch->assume(n,true);
                std::cerr << ",\"true_bottom\":" << (branch->is_bottom()?"true":"false");
            }
            if (const auto* summary=dynamic_cast<const OctagonState*>(c->returns.get())) {
                if (!summary->is_bottom()) {
                    std::cerr << ",\"returns\":";
                    interval_json(summary->value(0));
                }
            }
            std::cerr << "}\n";
        }
    }
}
}
