#include "fdulang/interval.hpp"
#include <algorithm>
#include <stdexcept>

namespace fdulang {
namespace {

// Hull of the values in range satisfying x op bound. Check feasibility before
// adding/subtracting one: affine bounds may be INT64_MIN or INT64_MAX.
Interval filter_bound(Interval range, CompareOp op, std::int64_t bound) {
    switch (op) {
    case CompareOp::Less:
        if (range.lower >= bound) return {1, 0};
        if (range.upper >= bound) range.upper = bound - 1;
        break;
    case CompareOp::LessEqual:
        range.upper = std::min(range.upper, bound);
        break;
    case CompareOp::Greater:
        if (range.upper <= bound) return {1, 0};
        if (range.lower <= bound) range.lower = bound + 1;
        break;
    case CompareOp::GreaterEqual:
        range.lower = std::max(range.lower, bound);
        break;
    case CompareOp::Equal:
        return intersect_ranges(range, {bound, bound});
    case CompareOp::NotEqual:
        // An interval can remove an endpoint, but cannot represent a hole.
        if (range.lower == bound) ++range.lower;
        if (range.upper == bound) --range.upper;
        break;
    }
    return range;
}

// Project a comparison onto both independent operand intervals. Both results
// use the original endpoints, so updating one side cannot affect the other.
void filter_operands(Interval& left, CompareOp op, Interval& right) {
    const Interval old_left = left, old_right = right;
    switch (op) {
    case CompareOp::Less:
        left = filter_bound(old_left, CompareOp::Less, old_right.upper);
        right = filter_bound(old_right, CompareOp::Greater, old_left.lower);
        break;
    case CompareOp::LessEqual:
        left = filter_bound(old_left, CompareOp::LessEqual, old_right.upper);
        right = filter_bound(old_right, CompareOp::GreaterEqual, old_left.lower);
        break;
    case CompareOp::Greater:
        filter_operands(right, CompareOp::Less, left);
        break;
    case CompareOp::GreaterEqual:
        filter_operands(right, CompareOp::LessEqual, left);
        break;
    case CompareOp::Equal:
        left = right = intersect_ranges(old_left, old_right);
        break;
    case CompareOp::NotEqual:
        if (old_right.singleton())
            left = filter_bound(old_left, op, old_right.lower);
        if (old_left.singleton())
            right = filter_bound(old_right, op, old_left.lower);
        break;
    }
}

} // namespace

void IntervalState::join_with(const AbstractState& other) {
    const auto& rhs = compatible(other);
    // TODO LAB1-JOIN: Replace this conservative upper bound with the least
    // interval upper bound. Inputs have equal dimensions. Preserve bottom's
    // identity law; e.g. [1,2] join [4,5] must become [1,5].
    // Safe default: copy the first reachable state, otherwise forget values.
    if (rhs.bottom_) return;
    if (bottom_) { values_ = rhs.values_; bottom_ = false; return; }
    for (std::size_t i = 0; i < size(); ++i) {
        values_[i].lower = std::min(values_[i].lower, rhs.values_[i].lower);
        values_[i].upper = std::max(values_[i].upper, rhs.values_[i].upper);
    }
}

void IntervalState::widen_with(const AbstractState& other) {
    const auto& rhs = compatible(other);
    // TODO LAB1-WIDEN: Produce an upper bound that stabilizes for increasing
    // inputs. Keep stable bounds and send expanding bounds to the language
    // endpoints. Example: [0,1] widened with [0,2] becomes [0,INT32_MAX].
    // Safe default: after the first reachable state, any expansion gives top.
    if (rhs.bottom_) return;
    if (bottom_) { values_ = rhs.values_; bottom_ = false; return; }
    for (std::size_t i = 0; i < size(); ++i) {
        if (rhs.values_[i].lower < values_[i].lower)
            values_[i].lower = integer_min;
        if (rhs.values_[i].upper > values_[i].upper)
            values_[i].upper = integer_max;
    }
}

void IntervalState::assign(int target, NodeKind op, const Operand& left,
                           const Operand& right) {
    // TODO LAB1-ASSIGN: Handle Copy/Add/Sub/Neg. Evaluate operands in the old
    // state before updating target, including x=x+1 and x=x-x. Use int64 raw
    // endpoints and write() to keep all normally completing int32 results.
    // Example: [2,4]+[1,3] produces [3,7]. Preserve bottom.
    // Safe default: forget the target; leave other slots and bottom unchanged.
    if (bottom_) return;
    const Interval lhs = read(left);
    Interval result;
    switch (op) {
    case NodeKind::Copy:
        result = lhs;
        break;
    case NodeKind::Neg:
        result = {-lhs.upper, -lhs.lower};
        break;
    case NodeKind::Add: {
        const Interval rhs = read(right);
        result = {lhs.lower + rhs.lower, lhs.upper + rhs.upper};
        break;
    }
    case NodeKind::Sub: {
        const Interval rhs = read(right);
        if (!left.is_constant && !right.is_constant && left.variable == right.variable)
            result = {0, 0};
        else
            result = {lhs.lower - rhs.upper, lhs.upper - rhs.lower};
        break;
    }
    default:
        throw std::invalid_argument("unsupported interval assignment");
    }
    // Clipping retains normal int32 results; certain overflow yields bottom.
    write(target, result);
}

void IntervalState::assume(const Node& branch, bool truth) {
    // TODO LAB1-ASSUME: Keep every represented execution satisfying the chosen
    // branch. Negate the comparison for false edges. Handle strict integer
    // bounds, equality/disequality, identical operands, and optional affine
    // metadata via normalize_unary_guard(). Example: [0,10] with x<3 becomes
    // [0,2]. An impossible guard becomes bottom; unsupported relational guards
    // may remain unchanged.
    // Safe default: retain the entire input state, including bottom.
    if (bottom_) return;
    const CompareOp op = truth ? branch.comparison : negate_compare(branch.comparison);
    const bool same_slot = !branch.left.is_constant && !branch.right.is_constant
        && branch.left.variable == branch.right.variable;
    if (same_slot) {
        if (!compare_constants(0, op, 0)) { set_bottom(); return; }
    } else {
        Interval left = read(branch.left), right = read(branch.right);
        filter_operands(left, op, right);
        if (left.empty() || right.empty()) { set_bottom(); return; }
        if (!branch.left.is_constant) write(branch.left.variable, left);
        if (!branch.right.is_constant) write(branch.right.variable, right);
    }

    // The evaluated operands may be temporaries. Supported affine metadata
    // also propagates the guard back to its original source variable.
    const auto& condition = branch.condition;
    if (!condition.valid) return;
    if (condition.coefficients.empty()) {
        if (!compare_constants(condition.constant, op, 0)) set_bottom();
        return;
    }
    const auto guard = normalize_unary_guard(condition, op);
    if (guard.valid)
        write(guard.variable, filter_bound(value(guard.variable), guard.comparison, guard.bound));
}

} // namespace fdulang
