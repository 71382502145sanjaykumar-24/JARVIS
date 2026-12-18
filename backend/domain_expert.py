"""
JARVIS Advanced Domain Expert Engine
Provides symbolic calculus & mathematics (via SymPy), engineering calculations,
clinical/medical reference calculators, and executable multi-language programming templates.
"""

import re
import math
from typing import Optional, Dict, Any

try:
    import sympy as sp
    from sympy.parsing.sympy_parser import (
        parse_expr,
        standard_transformations,
        implicit_multiplication_application,
        convert_xor,
    )
    SYMPY_TRANSFORMS = standard_transformations + (
        implicit_multiplication_application,
        convert_xor,
    )
except Exception:
    sp = None
    SYMPY_TRANSFORMS = None


def _clean_math_expr(expr: str) -> str:
    """Normalizes natural math notation into SymPy-compatible syntax."""
    s = expr.strip()
    s = s.replace("^", "**").replace("×", "*").replace("÷", "/")
    s = re.sub(r"\be\*\*", "exp(", s)  # handled better via E**
    s = re.sub(r"\bln\(", "log(", s)
    return s


def _parse_sympy(expr_str: str):
    if not sp:
        return None
    cleaned = _clean_math_expr(expr_str)
    x, y, z, t = sp.symbols("x y z t")
    local_dict = {
        "x": x, "y": y, "z": z, "t": t,
        "e": sp.E, "pi": sp.pi, "oo": sp.oo, "inf": sp.oo,
        "sin": sp.sin, "cos": sp.cos, "tan": sp.tan,
        "asin": sp.asin, "acos": sp.acos, "atan": sp.atan,
        "sqrt": sp.sqrt, "log": sp.log, "ln": sp.log, "exp": sp.exp,
        "abs": sp.Abs,
    }
    return parse_expr(cleaned, local_dict=local_dict, transformations=SYMPY_TRANSFORMS)


def solve_calculus_or_math(query: str) -> Optional[Dict[str, Any]]:
    """Solves derivatives, integrals, limits, equations, and Taylor series symbolically."""
    if not sp:
        return None

    q = query.strip()
    x = sp.Symbol("x")

    # 1. Derivative: "differentiate ...", "derivative of ...", "d/dx ..."
    deriv_m = re.match(
        r"^(?:find\s+the\s+|calculate\s+the\s+)?(?:derivative\s+of|differentiate|diff|d/dx(?:\s+of)?)\s+(.+?)(?:\s+with\s+respect\s+to\s+([a-z]))?$",
        q,
        re.IGNORECASE,
    )
    if deriv_m:
        raw_expr = deriv_m.group(1).strip()
        var = sp.Symbol(deriv_m.group(2) or "x")
        try:
            expr = _parse_sympy(raw_expr)
            res = sp.diff(expr, var)
            simplified = sp.simplify(res)
            return {
                "intent": "calculus_derivative",
                "response": (
                    f"**Derivative with respect to `{var}`:**\n\n"
                    f"$$\\frac{{d}}{{d{var}}}\\left({sp.latex(expr)}\\right) = {sp.latex(simplified)}$$\n\n"
                    f"**Plain text:** `{simplified}`"
                ),
                "action_taken": False,
            }
        except Exception:
            return None

    # 2. Definite Integral: "integrate ... from a to b"
    def_int_m = re.match(
        r"^(?:find\s+the\s+|calculate\s+the\s+)?(?:integral\s+of|integrate)\s+(.+?)\s+from\s+([^\s]+)\s+to\s+([^\s]+)$",
        q,
        re.IGNORECASE,
    )
    if def_int_m:
        raw_expr, low_s, high_s = def_int_m.group(1), def_int_m.group(2), def_int_m.group(3)
        try:
            expr = _parse_sympy(raw_expr)
            low = _parse_sympy(low_s)
            high = _parse_sympy(high_s)
            res = sp.integrate(expr, (x, low, high))
            return {
                "intent": "calculus_integral",
                "response": (
                    f"**Definite Integral:**\n\n"
                    f"$$\\int_{{{sp.latex(low)}}}^{{{sp.latex(high)}}} {sp.latex(expr)}\\,dx = {sp.latex(res)}$$\n\n"
                    f"**Plain text:** `{res}`"
                ),
                "action_taken": False,
            }
        except Exception:
            return None

    # 3. Indefinite Integral: "integrate ...", "integral of ..."
    int_m = re.match(
        r"^(?:find\s+the\s+|calculate\s+the\s+)?(?:indefinite\s+)?(?:integral\s+of|integrate)\s+(.+?)(?:\s+dx)?$",
        q,
        re.IGNORECASE,
    )
    if int_m:
        raw_expr = int_m.group(1).strip()
        try:
            expr = _parse_sympy(raw_expr)
            res = sp.integrate(expr, x)
            return {
                "intent": "calculus_integral",
                "response": (
                    f"**Indefinite Integral:**\n\n"
                    f"$$\\int {sp.latex(expr)}\\,dx = {sp.latex(res)} + C$$\n\n"
                    f"**Plain text:** `{res} + C`"
                ),
                "action_taken": False,
            }
        except Exception:
            return None

    # 4. Limit: "limit of ... as x approaches ..."
    lim_m = re.match(
        r"^(?:find\s+the\s+)?limit\s+of\s+(.+?)\s+as\s+([a-z])\s*(?:->|approaches|to)\s*([^\s]+)$",
        q,
        re.IGNORECASE,
    )
    if lim_m:
        raw_expr, var_s, point_s = lim_m.group(1), lim_m.group(2), lim_m.group(3)
        try:
            expr = _parse_sympy(raw_expr)
            var = sp.Symbol(var_s)
            pt = _parse_sympy(point_s)
            res = sp.limit(expr, var, pt)
            return {
                "intent": "calculus_limit",
                "response": (
                    f"**Limit:**\n\n"
                    f"$$\\lim_{{{var} \\to {sp.latex(pt)}}} {sp.latex(expr)} = {sp.latex(res)}$$\n\n"
                    f"**Plain text:** `{res}`"
                ),
                "action_taken": False,
            }
        except Exception:
            return None

    # 5. Equation Solving: "solve x^2 - 5x + 6 = 0"
    eq_m = re.match(r"^(?:solve|find\s+roots\s+of)\s+(.+)$", q, re.IGNORECASE)
    if eq_m:
        raw_eq = eq_m.group(1).strip()
        try:
            if "=" in raw_eq:
                lhs_s, rhs_s = raw_eq.split("=", 1)
                eq = sp.Eq(_parse_sympy(lhs_s), _parse_sympy(rhs_s))
            else:
                eq = sp.Eq(_parse_sympy(raw_eq), 0)
            sols = sp.solve(eq, x)
            sol_latex = ", ".join(sp.latex(s) for s in sols)
            return {
                "intent": "algebra_solve",
                "response": (
                    f"**Solution for `x`:**\n\n"
                    f"$$x \\in \\left\\{{ {sol_latex} \\right\\}}$$\n\n"
                    f"**Plain text:** `{sols}`"
                ),
                "action_taken": False,
            }
        except Exception:
            return None

    # 6. Taylor Series: "taylor series of ..."
    tay_m = re.match(r"^(?:taylor|maclaurin)\s+series\s+of\s+(.+)$", q, re.IGNORECASE)
    if tay_m:
        try:
            expr = _parse_sympy(tay_m.group(1))
            res = sp.series(expr, x, 0, 6)
            return {
                "intent": "calculus_series",
                "response": (
                    f"**Taylor / Maclaurin Series (up to $O(x^6)$):**\n\n"
                    f"$${sp.latex(expr)} = {sp.latex(res)}$$"
                ),
                "action_taken": False,
            }
        except Exception:
            return None

    return None


def solve_engineering_or_medical(query: str) -> Optional[Dict[str, Any]]:
    """Provides clinical calculators (with disclaimer) and engineering reference calculations."""
    q = query.strip()

    # Clinical BMI Calculator: "bmi weight 70 height 1.75" or "bmi 70 kg 1.75 m"
    bmi_m = re.search(r"\bbmi\b.*?(?:weight\s*)?(\d+(?:\.\d+)?)\s*(?:kg)?.*?(?:height\s*)?(\d+(?:\.\d+)?)\s*(?:m|cm)?", q, re.IGNORECASE)
    if bmi_m:
        w = float(bmi_m.group(1))
        h = float(bmi_m.group(2))
        if h > 3.0:  # assume cm
            h = h / 100.0
        if h > 0:
            bmi = round(w / (h * h), 2)
            cat = "Underweight" if bmi < 18.5 else ("Normal weight" if bmi < 25 else ("Overweight" if bmi < 30 else "Obese"))
            return {
                "intent": "medical_calculator",
                "response": (
                    f"**Body Mass Index (BMI):** `{bmi} kg/m²` (**{cat}**)\n\n"
                    f"$$\\text{{BMI}} = \\frac{{{w}}}{{{h}^2}} = {bmi}$$\n\n"
                    "_Note: For educational/clinical reference only; interpret alongside full clinical evaluation._"
                ),
                "action_taken": False,
            }

    # Mean Arterial Pressure: "map sbp 120 dbp 80"
    map_m = re.search(r"\b(?:map|mean arterial pressure)\b.*?(\d+(?:\.\d+)?)\D+(\d+(?:\.\d+)?)", q, re.IGNORECASE)
    if map_m:
        sbp, dbp = float(map_m.group(1)), float(map_m.group(2))
        map_val = round((sbp + 2 * dbp) / 3.0, 1)
        return {
            "intent": "medical_calculator",
            "response": (
                f"**Mean Arterial Pressure (MAP):** `{map_val} mmHg`\n\n"
                f"$$\\text{{MAP}} = \\frac{{\\text{{SBP}} + 2(\\text{{DBP}})}}{{3}} = \\frac{{{sbp} + 2({dbp})}}{{3}} = {map_val}\\text{{ mmHg}}$$\n\n"
                "_Normal adult range: 70–100 mmHg. For clinical reference only._"
            ),
            "action_taken": False,
        }

    # Ohm's Law: "ohm's law current 2 resistance 10" or "voltage for I=2 R=10"
    ohm_m = re.search(r"\bohm'?s?\s+law\b", q, re.IGNORECASE)
    if ohm_m:
        return {
            "intent": "engineering_formula",
            "response": (
                "**Ohm's Law & Electrical Power:**\n\n"
                "- Voltage: $$V = I \\times R$$ (Volts)\n"
                "- Current: $$I = \\frac{V}{R}$$ (Amperes)\n"
                "- Power: $$P = V \\times I = I^2 R = \\frac{V^2}{R}$$ (Watts)"
            ),
            "action_taken": False,
        }

    return None


CODE_TEMPLATES = {
    "binary search": (
        "**Binary Search in Python** — Time Complexity: $O(\\log n)$, Space: $O(1)$\n\n"
        "```python\n"
        "def binary_search(arr: list[int], target: int) -> int:\n"
        "    left, right = 0, len(arr) - 1\n"
        "    while left <= right:\n"
        "        mid = left + (right - left) // 2\n"
        "        if arr[mid] == target:\n"
        "            return mid\n"
        "        elif arr[mid] < target:\n"
        "            left = mid + 1\n"
        "        else:\n"
        "            right = mid - 1\n"
        "    return -1\n\n"
        "if __name__ == '__main__':\n"
        "    nums = [2, 5, 8, 12, 16, 23, 38, 56]\n"
        "    print('Index of 23:', binary_search(nums, 23))\n"
        "```"
    ),
    "quicksort": (
        "**Quicksort in Python** — Average Time: $O(n \\log n)$, Worst: $O(n^2)$\n\n"
        "```python\n"
        "def quicksort(arr: list[int]) -> list[int]:\n"
        "    if len(arr) <= 1:\n"
        "        return arr\n"
        "    pivot = arr[len(arr) // 2]\n"
        "    left = [x for x in arr if x < pivot]\n"
        "    mid = [x for x in arr if x == pivot]\n"
        "    right = [x for x in arr if x > pivot]\n"
        "    return quicksort(left) + mid + quicksort(right)\n\n"
        "if __name__ == '__main__':\n"
        "    print(quicksort([33, 10, 55, 71, 29, 3]))\n"
        "```"
    ),
    "fibonacci": (
        "**Fibonacci Sequence (Iterative DP)** — Time: $O(n)$, Space: $O(1)$\n\n"
        "```python\n"
        "def fibonacci(n: int) -> list[int]:\n"
        "    if n <= 0:\n"
        "        return []\n"
        "    seq = [0, 1]\n"
        "    for _ in range(2, n):\n"
        "        seq.append(seq[-1] + seq[-2])\n"
        "    return seq[:n]\n\n"
        "if __name__ == '__main__':\n"
        "    print(fibonacci(10))\n"
        "```"
    ),
    "second highest salary": (
        "**SQL Query – Second Highest Salary**\n\n"
        "```sql\n"
        "SELECT MAX(salary) AS second_highest_salary\n"
        "FROM employees\n"
        "WHERE salary < (SELECT MAX(salary) FROM employees);\n"
        "```"
    ),
}


def solve_programming_query(query: str) -> Optional[Dict[str, Any]]:
    """Returns executable, complexity-annotated code for common CS/engineering algorithms."""
    lower = query.lower()
    if any(w in lower for w in ("code", "program", "script", "function", "query", "algorithm", "write", "implement")):
        for key, template in CODE_TEMPLATES.items():
            if key in lower:
                return {
                    "intent": "programming_code",
                    "response": template,
                    "action_taken": False,
                }
    return None
