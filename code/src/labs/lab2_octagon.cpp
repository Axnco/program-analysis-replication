#include "fdulang/octagon.hpp"

namespace fdulang {

void OctagonState::constrain(int x, int sx, int y, int sy, std::int64_t c) {
    // TODO LAB2-CONSTRAIN: Encode sx*x+sy*y<=c using the two signed views of
    // each variable. y=-1 denotes a unary constraint. Account for coherence,
    // identical variables, integer bounds, and tight closure via normalize().
    // Example: x+y<=5 constrains (+x)-(-y) and (+y)-(-x).
    // Safe default: ignore the constraint, retaining every possible state.
    const auto px = 2 * index(x) + (sx == 1 ? 0 : 1);
    reset_widening();
    if (bottom_) return;

    if (y == -1) {
        // Bound the unary constant before doubling it in the DBM.
        const auto minimum = sx == 1 ? integer_min : -integer_max;
        const auto maximum = sx == 1 ? integer_max : -integer_min;
        if (c < minimum) {
            set_bottom();
            return;
        }
        if (c >= maximum) return;
        add_difference(px, px ^ 1, 2 * c);
    } else {
        // Use -sy for the subtracted view. Equal views cancel on the diagonal.
        const auto qy = 2 * index(y) + (sy == 1 ? 1 : 0);
        if (px == qy) {
            if (c < 0) set_bottom();
            return;
        }
        const auto maximum = (sx == 1 ? integer_max : -integer_min)
            + (sy == 1 ? integer_max : -integer_min);
        if (c >= maximum) return;
        add_difference(px, qy, c);
    }
    normalize();
}

void OctagonState::forget(int variable) {
    // TODO LAB2-FORGET: Remove constraints involving both signed views of this
    // variable, retaining the closed consequences among all other variables.
    // Restore diagonal zero and normalize to add the language's int32 bounds.
    // Example: forgetting x from x=y and y=4 retains y=4 and makes x unknown.
    // Safe default: forget the whole reachable state, but preserve bottom.
    const auto positive = 2 * index(variable);
    reset_widening();
    if (bottom_) return;

    // The closed entries among the remaining views already include every
    // consequence that depended on the forgotten variable.
    for (auto view : {positive, positive ^ 1}) {
        for (std::size_t i = 0; i < width(); ++i) {
            dbm_[cell(view, i)] = DbmBound{};
            dbm_[cell(i, view)] = DbmBound{};
        }
        dbm_[cell(view, view)] = DbmBound::finite(0);
    }
    normalize();
}

void OctagonState::join_with(const AbstractState& other) {
    // TODO LAB2-JOIN: Compute the least octagonal upper bound of two tight-
    // closed states with equal dimensions. Preserve bottom's identity law.
    // Example: x-y<=1 joined with x-y<=3 must admit both sets of valuations.
    // Safe default: first reachable input is copied; any growth becomes top.
    const auto& rhs = compatible(other);
    reset_widening();
    if (rhs.bottom_ || rhs.leq(*this)) return;
    if (bottom_) {
        dbm_ = rhs.dbm_;
        bottom_ = false;
        return;
    }
    for (std::size_t i = 0; i < dbm_.size(); ++i)
        dbm_[i] = bound_max(dbm_[i], rhs.dbm_[i]);
    normalize();
}

void OctagonState::assign(int target, NodeKind op, const Operand& left,
                          const Operand& right) {
    // TODO LAB2-ASSIGN: Evaluate old operands, then assign Copy/Add/Sub/Neg.
    // Preserve exact +/-source+constant relations with affine_image(), even
    // for x=x+1 or x=-x; use a safe interval fallback for general expressions.
    // Example: y=10-x should preserve x+y=10. Only int32 results may continue.
    // Safe default: forget target (the default forget conservatively loses all
    // relations); leave bottom unchanged.
    if (bottom_) return;
    const auto lhs = read(left);
    Interval result;
    switch (op) {
    case NodeKind::Copy:
    case NodeKind::Neg: {
        const int sign = op == NodeKind::Copy ? 1 : -1;
        if (!left.is_constant) {
            affine_image(target, left.variable, sign, 0);
            return;
        }
        const auto constant = sign * lhs.lower;
        result = {constant, constant};
        break;
    }
    case NodeKind::Add:
    case NodeKind::Sub: {
        const bool subtract = op == NodeKind::Sub;
        if (!left.is_constant && right.is_constant) {
            const auto offset = static_cast<std::int64_t>(right.constant);
            affine_image(target, left.variable, 1, subtract ? -offset : offset);
            return;
        }
        if (left.is_constant && !right.is_constant) {
            affine_image(target, right.variable, subtract ? -1 : 1, lhs.lower);
            return;
        }

        const auto rhs = read(right);
        if (!subtract)
            result = {lhs.lower + rhs.lower, lhs.upper + rhs.upper};
        else if (!left.is_constant && left.variable == right.variable)
            result = {0, 0};
        else
            result = {lhs.lower - rhs.upper, lhs.upper - rhs.lower};
        break;
    }
    default:
        throw std::invalid_argument("unsupported octagon assignment");
    }

    forget(target);
    add_interval(target, result);
}

void OctagonState::assume(const Node& branch, bool truth) {
    // TODO LAB2-ASSUME: Filter the chosen branch using signed octagonal guards
    // and safe fallbacks. Negate comparisons on false edges. Handle strict
    // integer bounds, == as two inequalities, and != as two branches joined.
    // assume_inequality() prepares <, <=, >, >= guards and calls constrain().
    // Example: after x+y=10, x+y!=10 must become bottom. Apply operand and
    // source-condition guards; the helper ignores unsupported metadata.
    // Safe default: retain the entire state, including bottom.
    reset_widening();
    if (bottom_) return;

    const CompareOp comparison = truth ? branch.comparison : negate_compare(branch.comparison);
    const auto filter = [&](const LinearExpr& expression) {
        switch (comparison) {
        case CompareOp::Equal:
            assume_inequality(expression, CompareOp::LessEqual);
            assume_inequality(expression, CompareOp::GreaterEqual);
            break;
        case CompareOp::NotEqual: {
            auto greater = *this;
            assume_inequality(expression, CompareOp::Less);
            greater.assume_inequality(expression, CompareOp::Greater);
            join_with(greater);
            break;
        }
        default:
            assume_inequality(expression, comparison);
            break;
        }
    };

    LinearExpr operands;
    const auto add_operand = [&](const Operand& operand, int sign) {
        if (operand.is_constant) {
            operands.constant += sign * static_cast<std::int64_t>(operand.constant);
        } else {
            auto& coefficient = operands.coefficients[operand.variable];
            coefficient += sign;
            if (coefficient == 0) operands.coefficients.erase(operand.variable);
        }
    };
    add_operand(branch.left, 1);
    add_operand(branch.right, -1);
    filter(operands);

    // The operands may be temporary slots. The source guard can recover the
    // relation between original variables after an interval fallback.
    if (!bottom_ && branch.condition.valid) filter(branch.condition);
}

} // namespace fdulang
