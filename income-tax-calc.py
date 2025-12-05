import argparse
import sys
import json
import math
import pathlib

try:
    import tomllib
except ImportError:
    sys.exit("Python 3.11+ required for tomllib")

def load_config(path):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        sys.exit(f"Error: Config file '{path}' not found.")
    except Exception as e:
        sys.exit(f"Error parsing config file: {e}")

def calculate_social_insurance(income, rates):
    """
    Calculate social insurance deduction based on income and rates.
    """
    total_rate = rates.get('health_rate', 0.0) + \
                 rates.get('pension_rate', 0.0) + \
                 rates.get('employment_rate', 0.0)
    return math.floor(income * total_rate)

def calculate_taxable_income(gross_income, social_insurance, total_deductions):
    """
    Calculate taxable income.
    Taxable Income = Gross Income - Social Insurance - Deductions
    Rounded down to the nearest 1,000 yen.
    """
    raw_taxable = gross_income - social_insurance - total_deductions
    if raw_taxable <= 0:
        return 0
    # Round down to nearest 1000
    return math.floor(raw_taxable / 1000) * 1000

def calculate_tax_from_brackets(taxable_income, brackets):
    """
    Calculate income tax based on progressive tax brackets.
    """
    if taxable_income <= 0:
        return 0

    if not brackets:
        # Should we assume 0 tax if no brackets provided?
        return 0

    # Ensure brackets are sorted by min
    sorted_brackets = sorted(brackets, key=lambda x: x['min'])

    selected_bracket = None
    for b in sorted_brackets:
        # Check if taxable_income falls within [min, max)
        # Handle the case where max might be missing or implicit (infinite)
        # The provided TOML structure has explicit max.
        b_max = b.get('max', float('inf'))

        if b['min'] <= taxable_income < b_max:
            selected_bracket = b
            break

    # If we reached here and have a bracket (or it's the last one)
    if selected_bracket is None:
        # It might be above the highest max if the brackets don't cover infinity properly,
        # but usually the last bracket covers up to infinity.
        # Let's assume the last bracket covers everything above its min if no other matches.
        if taxable_income >= sorted_brackets[-1]['min']:
            selected_bracket = sorted_brackets[-1]
        else:
            return 0 # Should not happen if brackets start at 0

    rate = selected_bracket['rate']
    deduction = selected_bracket['deduction']

    tax = (taxable_income * rate) - deduction
    return math.floor(tax)

def calculate_resident_tax(taxable_income):
    """
    Calculate resident tax. Assuming flat 10% rate + 5000 yen per capita is standard,
    but requirements example implies just 10% of taxable.
    Output example: 5820000 taxable -> 582000 resident tax.
    So strict 10% calculation.
    """
    return math.floor(taxable_income * 0.10)

def simulate_monthly_withholding(monthly_salary, social_insurance_amt, annual_deductions, brackets):
    """
    Simulate monthly withholding tax.
    Method: Annualize the monthly net income (after SI), subtract annual deductions,
    calculate annual tax, divide by 12.
    """
    if not brackets:
        return 0

    # 1. Annualize income after SI
    projected_annual_net_income = (monthly_salary - social_insurance_amt) * 12

    # 2. Subtract deductions (Basic deduction + others)
    # Note: In real withholding, only basic deduction/spouse/dependents are considered in a specific way.
    # We will use the total annual deductions provided in config for simplicity.
    projected_taxable = projected_annual_net_income - annual_deductions

    if projected_taxable < 0:
        projected_taxable = 0
    else:
        # Round down to 1000
        projected_taxable = math.floor(projected_taxable / 1000) * 1000

    # 3. Calculate Annual Tax on this projected amount
    projected_annual_tax = calculate_tax_from_brackets(projected_taxable, brackets)

    # 4. Divide by 12 for monthly amount
    return math.floor(projected_annual_tax / 12)

def main():
    parser = argparse.ArgumentParser(description="Calculate Income Tax and Resident Tax")
    parser.add_argument("config", nargs="?", default="config.toml", help="Path to configuration TOML file")
    args = parser.parse_args()

    config = load_config(args.config)

    # Extract sections
    salary_section = config.get('salary', {})
    bonus_section = config.get('bonus', {})
    tax_section = config.get('tax', {})
    si_section = config.get('social_insurance', {})
    deductions_section = config.get('deductions', {})
    brackets = config.get('brackets', [])

    if not brackets:
        table_path = tax_section.get('income_tax_table_path')
        if table_path:
            # Try to load from external file
            try:
                # If path is relative, it should be relative to CWD or config file location?
                # We'll assume CWD.
                with open(table_path, "rb") as f:
                    table_config = tomllib.load(f)
                    brackets = table_config.get('brackets', [])
            except Exception as e:
                # Warning
                print(f"Warning: Could not load brackets from {table_path}: {e}", file=sys.stderr)

    # Basic Deduction
    basic_deduction = tax_section.get('basic_deduction', 480000)

    # Other Deductions
    other_deductions_sum = sum(deductions_section.values())
    total_fixed_deductions = basic_deduction + other_deductions_sum

    # Process Months
    annual_salary_income = 0
    annual_si = 0
    monthly_withholding = {}

    # Iterate month_1 to month_12
    for i in range(1, 13):
        key = f"month_{i}"
        salary = salary_section.get(key, 0)

        # Social Insurance for this month
        si_amt = calculate_social_insurance(salary, si_section)

        annual_salary_income += salary
        annual_si += si_amt

        # Withholding Simulation
        # For simulation, we use the total fixed deductions (annual)
        withholding = simulate_monthly_withholding(salary, si_amt, total_fixed_deductions, brackets)
        monthly_withholding[str(i)] = withholding

    # Process Bonuses (July, December)
    # Bonuses also have social insurance and withholding
    # For bonus withholding, usually it's a specific rate based on previous month's salary.
    # For this simulation, we'll treat it similarly or just ignore withholding for bonus in "monthly_withholding" map?
    # The requirement says "Monthly withholding" (for the 12 months).
    # It doesn't explicitly ask for Bonus withholding in the monthly map, but "Monthly withholding" usually refers to salary.
    # The example output keys are "1" to "12". So we only output salary withholding there.
    # But we must include bonus income in the Annual totals.

    bonus_income = 0
    bonus_si = 0

    for bonus_key, bonus_amt in bonus_section.items():
        if bonus_amt > 0:
            si_b = calculate_social_insurance(bonus_amt, si_section)
            bonus_income += bonus_amt
            bonus_si += si_b

    # Total Annual Calculations
    total_annual_income = annual_salary_income + bonus_income
    total_annual_si = annual_si + bonus_si

    # Taxable Income
    final_taxable_income = calculate_taxable_income(total_annual_income, total_annual_si, total_fixed_deductions)

    # Annual Income Tax
    annual_income_tax = calculate_tax_from_brackets(final_taxable_income, brackets)

    # Resident Tax
    annual_resident_tax = calculate_resident_tax(final_taxable_income)

    # Construct Result
    result = {
        "annual_income": total_annual_income,
        "annual_social_insurance": total_annual_si,
        "taxable_income": final_taxable_income,
        "income_tax": annual_income_tax,
        "resident_tax": annual_resident_tax,
        "monthly_withholding": monthly_withholding
    }

    print(json.dumps(result, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
