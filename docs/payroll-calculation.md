# SmartHR payroll calculation

## Scope

The payroll engine supports Tanzania Mainland and Zanzibar as effective-dated jurisdiction values. It does not activate statutory figures without an organization-reviewed verified rule record.

## Calculation sequence

1. Lock the current employee-period run identity using `(organization, payroll period, employee)`.
2. Select the effective salary record for the payroll start date.
3. Add fixed or percentage allowances.
4. Add approved overtime based on persisted attendance overtime minutes.
5. Deduct approved unpaid leave and derived absence only when represented by approved leave or persisted absence records.
6. Calculate taxable income from basic salary and taxable allowances/benefits.
7. Apply the verified PAYE rule's progressive brackets.
8. Apply the first verified effective NSSF or PSSSF pension scheme.
9. Apply authorized employee deductions and capped loan repayments.
10. Calculate verified SDL/WCF employer contributions where effective and applicable.
11. Derive gross, employee deductions, employer contributions, and net salary using `Decimal`.

## Decimal precision

Monetary values are stored as decimal fields and all calculation helpers use `Decimal` with half-up quantization to two decimal places. The system does not use floating-point arithmetic for monetary totals.

## Statutory rule controls

`StatutoryRule.status` supports `unverified`, `verified`, and `inactive`. Production payroll processing requires a verified effective PAYE rule. A verified rule requires:

- jurisdiction;
- rule type;
- effective start date;
- legal source;
- verification date;
- valid JSON configuration.

No statutory source is preloaded. The developer, administrator, or payroll reviewer must verify the rule against current authoritative TRA, pension-fund, Ministry, and jurisdiction publications before marking it verified.

## PAYE configuration

PAYE rules use:

```json
{
  "brackets": [
    {"minimum": "0", "maximum": "270000", "rate": "0"},
    {"minimum": "270000", "maximum": "520000", "rate": "0.08"},
    {"minimum": "520000", "maximum": null, "rate": "0.25"}
  ]
}
```

The bracket fixture above is intentionally a test/configuration example, not a declaration of current Tanzanian law.

## Pension configuration

NSSF/PSSSF rules use `employee_rate`, `employer_rate`, and optional `monthly_limit`. The engine selects a verified effective rule and never assumes membership.

## SDL and WCF

SDL/WCF rules use `basis`, `rate`, and optional `minimum_employee_count`. Employer-only contributions are componentized separately and are never deducted from net salary.

## Known limitations

- TRA, NSSF, PSSSF, SDL, WCF, Finance Act, Zanzibar, and source-register values are not legally verified.
- Loan deduction is capped at 40% of gross salary as an organization guard; jurisdiction-specific legal limits require legal review.
- Payslip PDF generation is a text PDF implementation without a licensed report-template library.
- Bank exports prepare schedules only and do not transfer funds.
- Monthly, fortnightly, and weekly salary frequencies are modeled, but period processing is monthly in this release.
