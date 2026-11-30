"""Curated evidence used to ground Gemini's analysis.

Each claim is a short paraphrase checked against the source on REVIEWED_ON.
Re-check entries when guidelines change (ADA publishes a new edition yearly).
"""

REVIEWED_ON = "2026-11-28"

EVIDENCE = {
    "ADA2026-HYPO": {
        "claim": (
            "Level 1 hypoglycemia is glucose below 70 mg/dL and at least "
            "54 mg/dL. Level 2 is glucose below 54 mg/dL. Level 3 is a severe "
            "event with altered mental or physical status needing assistance."
        ),
        "limits": "Level 3 cannot be determined from glucose values alone.",
        "title": "ADA Standards of Care in Diabetes 2026, Section 6",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12690178/",
        "locator": "Table 6.4",
        "doi": "10.2337/dc26-S006",
    },
    "ADA2026-CGM": {
        "claim": (
            "For many nonpregnant adults using CGM, goals are over 70% of time "
            "at 70-180 mg/dL, under 4% below 70 mg/dL, and under 1% below "
            "54 mg/dL. Over 180 mg/dL is level 1 hyperglycemia and over 250 "
            "mg/dL is level 2. Goals are individualized and differ for some groups."
        ),
        "limits": (
            "Applies to percent of time on adequate CGM data (about 10-14 days "
            "with at least 70% wear), not to a few isolated readings."
        ),
        "title": "ADA Standards of Care in Diabetes 2026, Section 6",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12690178/",
        "locator": "Table 6.2; recommendations 6.3b-c",
        "doi": "10.2337/dc26-S006",
    },
    "ADA2026-KETONES": {
        "claim": (
            "People at risk for diabetic ketoacidosis should measure ketones "
            "when they have symptoms or possible triggers such as illness or "
            "missed insulin, particularly if glucose is over 200 mg/dL."
        ),
        "limits": "A glucose value alone does not show ketoacidosis.",
        "title": "ADA Standards of Care in Diabetes 2026, Section 6",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12690178/",
        "locator": "Hyperglycemic Crises section",
        "doi": "10.2337/dc26-S006",
    },
    "BATTELINO2019-CV": {
        "claim": (
            "The international time-in-range consensus uses a glucose "
            "coefficient of variation of 36% or less as a variability target."
        ),
        "limits": (
            "The target is meant for longer CGM periods (about 14 days). Do not "
            "apply it clinically to a 24-hour sample or sparse readings."
        ),
        "title": "Battelino et al., Diabetes Care 2019;42:1593-1603",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC6973648/",
        "locator": "Table 2, glycemic variability",
        "doi": "10.2337/dci19-0028",
    },
    "MANOHAR2013-ACTIVITY": {
        "claim": (
            "In an inpatient walking study, accelerometer output was more "
            "sensitive than heart rate to low-intensity activity, so heart "
            "rate alone may not show light walking."
        ),
        "limits": (
            "17 analyzed adults, 8 with type 1 diabetes; finger-clip heart "
            "rate and waist accelerometers. Did not test step counts from "
            "consumer devices or any link to glucose."
        ),
        "title": "Manohar et al., Diabetes Technol Ther 2013;15:751-757",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC3757536/",
        "locator": "Results",
        "doi": "10.1089/dia.2013.0044",
    },
    "WILSON2017-RESTING-HR": {
        "claim": (
            "In one study, adults with uncomplicated type 1 diabetes had a "
            "higher average resting heart rate than matched adults without "
            "diabetes (74 vs 65 beats per minute)."
        ),
        "limits": (
            "Small cross-sectional group comparison (23 vs 17) under supine "
            "resting conditions. Not a normal range or threshold, and not "
            "applicable to readings not known to be at rest."
        ),
        "title": "Wilson et al., 2017, Resting heart rate variability and "
                 "exercise capacity in Type 1 diabetes",
        "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC5408283/",
        "locator": "Results",
        "doi": "10.14814/phy2.13248",
    },
    "ADA-EXERCISE": {
        "claim": (
            "Physical activity can cause low glucose during or long after "
            "activity, for up to 24 hours or more. Check glucose before activity."
        ),
        "limits": (
            "Risk depends on treatment, meals, and the length and intensity "
            "of activity."
        ),
        "title": "American Diabetes Association, Blood Glucose and Exercise",
        "url": "https://diabetes.org/health-wellness/fitness/blood-glucose-and-exercise",
        "locator": "Guidance on low glucose and physical activity",
    },
    "RIDDELL2017-TYPE": {
        "claim": (
            "In type 1 diabetes, continuous aerobic exercise usually lowers "
            "glucose, while brief intense or anaerobic exercise may keep it "
            "stable or raise it."
        ),
        "limits": "Individual responses vary. Consensus statement from 2017.",
        "title": "Riddell et al., Lancet Diabetes Endocrinol 2017",
        "url": "https://discovery.dundee.ac.uk/ws/files/12064361/THELANCETDE_D_16_00234R3_Nov_20_clean.pdf",
        "locator": "Author manuscript pp. 6-8, Dysglycaemia during exercise and Exercise Goals and Glycaemic Targets",
        "doi": "10.1016/S2213-8587(17)30014-1",
    },
}

# Not sent to Gemini. These inform the design (no forecasting) and cannot
# support a statement about an individual patient.
BACKGROUND_RESEARCH = [
    # Systematic review: most assessed analyses at high risk of bias; little
    # external or prospective validation.
    "https://doi.org/10.2196/100653",
    # Type 1 diabetes forecasting with trained LLM-based time-series models at
    # 60-120 minutes; not a test of prompting Gemini.
    "https://doi.org/10.1016/j.cmpb.2025.108737",
    # Aamodt and Powers: review of type 1 diabetes pathophysiology and
    # classification; no claim needed to interpret these readings.
    "https://doi.org/10.1111/dom.16628",
]
