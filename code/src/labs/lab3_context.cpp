#include "fdulang/lab3.hpp"
#include <algorithm>

namespace fdulang {
namespace {

std::unique_ptr<AbstractState> joined(const AbstractState& current, const AbstractState& incoming) {
    auto result = current.clone();
    result->join_with(incoming);
    return result;
}

}

CallString next_context(const CallString& caller, int call_site, std::size_t k) {
    // TODO(Lab3.1): retain the final k call sites, ordered oldest to newest.
    if (k == 0) return {}; // Safe fallback: merge every invocation of each function.

    const auto keep = std::min(caller.size(), k - 1);
    CallString context;
    context.reserve(keep + 1);
    context.insert(context.end(), caller.end() - keep, caller.end());
    context.push_back(call_site);
    return context;
}

std::unique_ptr<AbstractState> bind_call_arguments(
    const AbstractState& caller, const Node& call, const FunctionCfg& callee,
    const DomainFactory&) {
    // TODO(Lab3.2): parallel argument binding, including relational information.
    auto arguments = caller.remap(call.arguments);
    return arguments->embed(callee.variables.size(), callee.parameters);
}

std::unique_ptr<AbstractState> join_call_entry(
    const AbstractState& current, const AbstractState& incoming,
    const DomainFactory&, std::size_t) {
    // TODO(Lab3.3): merge existing entry and new invocation with the domain join.
    return joined(current, incoming);
}

std::unique_ptr<AbstractState> join_return_summary(
    const AbstractState& current, const AbstractState& incoming, const DomainFactory&) {
    // TODO(Lab3.4): merge all reachable normal-return values in this context.
    return joined(current, incoming);
    // The solver calls this hook only after reaching a normal Return.
}

} // namespace fdulang
