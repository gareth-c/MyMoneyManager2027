"""A made-up version 2 data folder, written exactly as version 2 wrote it."""

import json
from pathlib import Path

FILES = {
    "assets.csv": (
        "ID,Date,Description,Symbol,Exchange,Platform,Shares,Purchase Price,Currency,Type,"
        "Owner,ISIN\n"
        'a1,2024-02-29,"Comma, ""quote"" é",abc,XETRA,Broker,1.23456789,10.005,EUR,E,Alex,'
        "IE0000000001\n"
        "a2,2025-01-02,Other,XYZ,NYSE,Broker,3,0,USD,R,Sam,\n"
    ),
    "future-rsus.csv": (
        "ID,Date,Description,Symbol,Exchange,Platform,Shares,Grant Price,Vesting Date,"
        "Currency,Owner\n"
        "r1,2024-03-01,Grant,ABC,NASDAQ,Plan,12.5,101.125,2028-03-01,USD,Alex\n"
    ),
    "cash.csv": (
        "ID,Owner,Institution,Currency,Balance,APR,Date Updated,Account Type,Maturity Date,"
        "Country,Withholding,Guarantee\n"
        "c1,Alex,Bank,EUR,1000.505,2.25,2026-12-31,Deposit,2027-06-30,Ireland,Yes,Covered\n"
        "c2,Alex,Bank,EUR,5.00,0.00,2026-01-01,Demand,,,,\n"
    ),
    "properties.csv": (
        "ID,PropertyName,PurchaseDate,PurchasePrice,CurrentValue,Currency,Owners,Use,Mortgage,"
        "MortgageRate,RentalIncome,Valuation\n"
        "p1,House,2020-05-17,250000.00,310000.55,EUR,Alex;Sam,Rental,100000.00,3.15,12000,Agent\n"
    ),
    "pensions.csv": (
        "ID,Provider,Owner,PotValue,Currency,StartDate,AnnualContribution,Notes,Type,EquityPct,"
        "BondPct,CashPct,Funds,EmployerContribution\n"
        'n1,Provider,Alex,50000.25,EUR,2015-09-01,6000.00,"Line one\nLine two",PRSA,70,20,10,'
        "World,2000\n"
    ),
    "users.csv": (
        "Name,DateOfBirth,RetirementAge,Role,Residence,TaxRate,Salary,Employer,RiskTolerance,"
        "TradingWindow\n"
        "Alex,1980-04-05,66,Parent,Ireland,40,60000,Employer,3,Yes\n"
        "Sam,2012-07-08,67,Child,,,,,,\n"
    ),
    "ai_export_profile.json": json.dumps(
        {"fields": {"spend": "1000"}, "wrappers": {"Alex|Broker": "Taxable"},
         "liabilities": "Loan; 5"}, indent=2),
}


def write(**changes):
    """Write the files into data/; a keyword such as cash_csv="..." replaces one."""
    for name, body in FILES.items():
        key = name.replace("-", "_").replace(".", "_")
        Path("data", name).write_text(changes.get(key, body), encoding="utf-8")


def snapshot():
    """Return the bytes of every file directly in data/."""
    return {path.name: path.read_bytes() for path in Path("data").iterdir()
            if path.is_file() and path.suffix in (".csv", ".json")}
