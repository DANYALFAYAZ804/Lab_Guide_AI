"""Seed demo institution: 1 department, 2 labs, 5 equipment, 4 experiments, demo users,
and 2 pre-existing library videos (one exact Active match, one English-only similar) so the
duplicate-prevention and similar-offer flows are demonstrable out of the box."""
import uuid

from .auth import hash_password
from .models import (
    ContentVersion, Department, Equipment, EquipmentAlias, EquipmentComponent,
    Experiment, ExperimentEquipment, ExperimentStep, Laboratory, PpeRequirement,
    Role, SafetyInfo, User, Video, VideoScript, VideoSubtitle,
    equipment_safety_hash, experiment_safety_hash,
)
from .services import build_script_scenes, _vtt_from_scenes

DEMO_PASSWORD = "student1234"


def _user(db, email, name, roles, **kw):
    u = User(email=email, full_name=name, password_hash=hash_password(DEMO_PASSWORD), **kw)
    u.roles = [db.query(Role).filter(Role.name == r).first() for r in roles]
    db.add(u)
    db.flush()
    return u


def seed(db):
    if db.query(User).count():
        return "already seeded"
    for name, desc in [("student", "Learns with published catalogue"),
                       ("instructor", "Reviews and approves content"),
                       ("technician", "Maintains equipment and safety records"),
                       ("content_admin", "Manages publishing and videos"),
                       ("platform_admin", "Users, settings, QA")]:
        db.add(Role(name=name, description=desc))
    db.flush()

    dept = Department(name="Physics & Chemistry", code="PHYS-CHEM")
    db.add(dept); db.flush()
    lab_p = Laboratory(name="Physics Laboratory", code="LAB-PHYS", department_id=dept.id, room="Room 204")
    lab_c = Laboratory(name="Chemistry Laboratory", code="LAB-CHEM", department_id=dept.id, room="Room 118")
    db.add_all([lab_p, lab_c]); db.flush()

    admin = _user(db, "admin@labguide.local", "Platform Admin", ["platform_admin", "content_admin"])
    tech = _user(db, "tech@labguide.local", "Lab Technician", ["technician"], department_id=dept.id)
    instructor = _user(db, "instructor@labguide.local", "Physics Instructor", ["instructor"], department_id=dept.id)
    student = _user(db, "student@labguide.local", "Demo Student", ["student"], department_id=dept.id, laboratory_id=lab_p.id)
    _ = (admin, tech, instructor, student)

    def eq(code, name_en, name_ur, lab, category, desc, principle, specs, level, aliases, components, ppe, hazards, emergency, published=True):
        e = Equipment(code=code, name_en=name_en, name_ur=name_ur, department_id=dept.id, laboratory_id=lab.id,
                      category=category, description=desc, working_principle=principle, specifications=specs,
                      safety_level=level, status="published" if published else "draft", current_version=1)
        db.add(e); db.flush()
        for a, lang in aliases:
            db.add(EquipmentAlias(equipment_id=e.id, alias=a, language=lang))
        for i, (n, f, w) in enumerate(components):
            db.add(EquipmentComponent(equipment_id=e.id, name=n, function=f, why_it_matters=w, sort_order=i))
        for p in ppe:
            db.add(PpeRequirement(equipment_id=e.id, item=p))
        db.add(SafetyInfo(equipment_id=e.id, hazards=hazards, emergency_notes=emergency,
                          supervision_required=(level == "high")))
        db.flush()
        db.expire(e)
        db.add(ContentVersion(entity_type="equipment", entity_id=e.id, version=1,
                              safety_hash=equipment_safety_hash(e), snapshot={"code": code}))
        return e

    centrifuge = eq(
        "EQ-PHY-003", "Laboratory Centrifuge", "لیبارٹری سینٹری فیوج", lab_p, "Separation",
        "Separates mixtures by spinning samples at high speed so denser components move outward.",
        "Samples rotate around an axis; centripetal acceleration (a = omega^2 * r) throws denser "
        "particles outward faster than the surrounding liquid, separating them in seconds instead of hours.",
        {"max_speed_rpm": "12000", "rotor_capacity": "8 x 15 mL tubes"},
        "medium",
        [("centrifuge", "en"), ("centrifuge machine", "roman-ur"), ("ghumane wali machine", "roman-ur")],
        [("Rotor", "Holds tubes and spins them around the central axis.", "Uneven loading makes the rotor vibrate dangerously."),
         ("Lid", "Keeps tubes contained if a tube breaks.", "Never open while spinning — fragments can be ejected."),
         ("Speed control", "Sets rotation speed (rpm).", "Speed determines the separating force.")],
        ["Lab coat", "Safety glasses"], "Imbalance can damage the machine or eject fragments if the lid is open.",
        "Stop the machine, keep the lid closed, and notify lab staff.")
    microscope = eq(
        "EQ-PHY-001", "Optical Microscope", "آپٹیکل مائیکروسکوپ", lab_p, "Optics",
        "Magnifies small specimens using lenses so fine detail becomes visible.",
        "An objective lens forms a magnified real image, and the eyepiece magnifies it further "
        "(total magnification = objective x eyepiece).",
        {"magnification": "40x-1000x", "illumination": "LED"},
        "low",
        [("microscope", "en"), ("khurdabeen", "roman-ur"), ("microscop", "roman-ur")],
        [("Objective lenses", "Magnify the specimen (4x to 100x).", "Start on the lowest power to find the specimen."),
         ("Stage", "Flat platform that holds the slide.", "The slide must be centred over the light."),
         ("Focus knobs", "Move the stage/lens to sharpen the image.", "Coarse focus only on low power, or the slide may crack.")],
        ["Safety glasses"], "Glass slides can cut skin if broken.", "Carefully collect broken glass with a brush, never bare hands.")
    spectro = eq(
        "EQ-CHEM-007", "UV-Vis Spectrophotometer", "یو وی وز سپیکٹرو فوٹومیٹر", lab_c, "Analysis",
        "Measures how much light a sample absorbs at each wavelength to determine concentration.",
        "A beam passes through the sample; absorbance follows the Beer-Lambert law (A = epsilon * l * c), "
        "so concentration can be calculated from measured absorbance.",
        {},  # deliberately missing: UI/API must disclose, not invent (TC-08/09 demo)
        "low",
        [("spectrophotometer", "en"), ("spectro meter", "roman-ur"), ("uv vis", "en")],
        [("Light source", "Produces the beam of wavelengths.", "The sample only absorbs specific wavelengths."),
         ("Cuvette holder", "Positions the sample cell in the beam.", "Marks/fingerprints on the cuvette distort readings."),
         ("Detector", "Measures transmitted light.", "Converts light intensity into the absorbance reading.")],
        ["Lab coat", "Safety glasses"], "UV light is contained; broken glass cuvettes can cut.",
        "Notify lab staff about broken glass.")
    autoclave = eq(
        "EQ-CHEM-002", "Autoclave", "آٹوکلیو", lab_c, "Sterilisation",
        "Sterilises equipment using high-pressure steam at 121 degrees C.",
        "Pressurised steam at 121 C denatures proteins and kills microbes far faster than boiling water at atmospheric pressure.",
        {"temperature": "121 C", "pressure": "15 psi"},
        "high",
        [("autoclave", "en"), ("pressure cooker steriliser", "en")],
        [("Chamber", "Sealed vessel holding steam and items.", "Pressure must build evenly for sterilisation."),
         ("Pressure gauge", "Shows chamber pressure.", "Never open until pressure returns to zero."),
         ("Safety valve", "Releases excess pressure automatically.", "A blocked valve makes the chamber dangerous.")],
        ["Heat-resistant gloves", "Lab coat", "Safety glasses"], "High-pressure steam causes severe burns; chamber can fail explosively if misused.",
        "Step away, do not force the lid open, and notify lab staff immediately.")
    phmeter = eq(
        "EQ-CHEM-011", "pH Meter", "پی ایچ میٹر", lab_c, "Measurement",
        "Measures the acidity or alkalinity (pH) of a solution using an electrode.",
        "The electrode develops a voltage proportional to pH (about 59 mV per pH unit at 25 C); "
        "the meter converts this voltage into a pH reading after calibration with buffer solutions.",
        {"range": "0-14 pH"}, "low",
        [("ph meter", "en"), ("acid meter", "roman-ur")],
        [("Glass electrode", "Senses hydrogen-ion concentration.", "Must be stored wet and rinsed between samples."),
         ("Reference electrode", "Provides a stable comparison voltage.", "Drift causes wrong readings — calibration fixes this."),
         ("Display", "Shows the calibrated pH value.", "Calibration buffers must match the expected range.")],
        ["Safety glasses"], "Buffers are mostly harmless; broken glass electrode can cut.",
        "Rinse electrode with distilled water and notify lab staff if damaged.")
    db.flush()

    def exp(code, name, lab, objective, materials, steps, expected, calc, formulas, mistakes, mins, links, safety_notes=""):
        e = Experiment(code=code, name=name, laboratory_id=lab.id, department_id=dept.id,
                       objective=objective, materials=materials, expected_results=expected,
                       calculations=calc, formulas=formulas, common_mistakes=mistakes,
                       estimated_duration_minutes=mins, safety_notes=safety_notes,
                       status="published", current_version=1)
        db.add(e); db.flush()
        for i, (t, d, w, s) in enumerate(steps, 1):
            db.add(ExperimentStep(experiment_id=e.id, sort_order=i, title=t, detail=d, why=w, safety_note=s))
        for eq_obj, role in links:
            db.add(ExperimentEquipment(experiment_id=e.id, equipment_id=eq_obj.id, role=role))
        db.flush()
        db.expire(e)
        db.add(ContentVersion(entity_type="experiment", entity_id=e.id, version=1,
                              safety_hash=experiment_safety_hash(e), snapshot={"code": code}))
        return e

    exp1 = exp("EXP-PHY-011", "Separating a mixture with the centrifuge", lab_p,
               "Use the centrifuge to separate sand from water and observe sedimentation.",
               ["Centrifuge tubes", "Sand-water mixture", "Balance"],
               [("Prepare two balanced tubes", "Fill two tubes with equal mixture and place them opposite each other.", "Equal opposite masses prevent dangerous imbalance/vibration.", "Wear safety glasses; check tubes for cracks."),
                ("Set speed and time", "Set 4000 rpm for 3 minutes per the manual.", "Enough force to sediment sand without shattering tubes.", "Keep lid closed before starting."),
                ("Run and observe", "Start the centrifuge and wait for it to stop fully.", "Sediment forms at the bottom only when spinning completes.", "Never open lid while spinning."),
                ("Record results", "Measure and record the sediment layer.", "Records let you compare expected vs observed separation.", "Decant liquid carefully away from the sediment.")],
               "Clear liquid on top, compact sand layer at the bottom of each tube.",
               "Relative centrifugal force: RCF = 1.118 x 10^-5 x r(cm) x (rpm)^2. With r = 10 cm and 4000 rpm, RCF is about 1789 g.",
               [{"formula": "RCF = 1.118e-5 * r * rpm^2", "note": "r is rotor radius in cm"}],
               [{"mistake": "Unbalanced tubes", "cause": "Tubes filled unequally or placed adjacently", "prevention": "Always balance opposite tubes by mass."},
                {"mistake": "Opening lid early", "cause": "Impatience while spinning", "prevention": "Wait for a full stop every time."}],
               30, [(centrifuge, "required")], "Safety glasses required; cracked tubes must not be used.")
    exp2 = exp("EXP-PHY-004", "Observing cells with the microscope", lab_p,
               "Prepare a slide and observe onion cells at increasing magnification.",
               ["Microscope", "Prepared slides", "Lens tissue"],
               [("Start on lowest objective", "Place slide on stage, select 4x objective, focus coarsely.", "Low power gives a wide field so the specimen is easy to find.", "Handle slides by edges; glass can cut."),
                ("Centre the specimen", "Move the stage until the specimen is centred.", "Centring keeps the specimen visible at higher power.", ""),
                ("Increase magnification", "Rotate to 10x, then refocus with fine knob only.", "Fine focus avoids crashing the lens into the slide.", "Never use coarse focus on high power.")],
               "Cell walls and nuclei become clearly visible at 10x-40x.",
               "Total magnification = objective magnification x eyepiece magnification (10x). E.g. 40x objective gives 400x total.",
               [{"formula": "M_total = M_objective x M_eyepiece"}], [], 45, [(microscope, "required")])
    exp3 = exp("EXP-CHEM-009", "Measuring pH of common solutions", lab_c,
               "Calibrate the pH meter and measure pH of distilled water, vinegar, and soap solution.",
               ["pH meter", "Buffer solutions pH 4 and 7", "Beakers", "Distilled water"],
               [("Calibrate at pH 7", "Rinse electrode, place in pH 7 buffer, adjust until reading stabilises.", "Calibration anchors the meter's voltage-to-pH conversion.", "Rinse electrode between buffers."),
                ("Calibrate at pH 4", "Rinse, place in pH 4 buffer, adjust slope/reading.", "Two-point calibration corrects both offset and slope.", ""),
                ("Measure samples", "Rinse electrode, dip in sample, record stable reading.", "Stable readings mean the electrode has equilibrated.", "Wipe electrode gently; never rub the glass bulb.")],
               "Distilled water near pH 7, vinegar acidic (pH 2-3), soap solution alkaline (pH 9-10).",
               "Each pH unit changes electrode voltage by about 59 mV at 25 C.",
               [{"formula": "pH = -log10[H+]"}], [{"mistake": "Skipping rinse", "cause": "Carry-over between samples", "prevention": "Rinse with distilled water every time."}], 40, [(phmeter, "required")])
    exp4 = exp("EXP-CHEM-021", "Sterilising glassware in the autoclave", lab_c,
               "Sterilise glassware using the autoclave under supervision and verify the cycle completed.",
               ["Autoclave", "Glassware to sterilise", "Heat-resistant gloves"],
               [("Load chamber", "Arrange items with space between them.", "Steam must circulate around every item.", "High-risk equipment: instructor supervision required."),
                ("Seal and run cycle", "Close lid, set 121 C / 15 psi for 20 minutes.", "These parameters achieve full sterilisation.", "Never open until pressure is zero."),
                ("Cool and unload", "Wait for pressure zero, open away from face, unload with gloves.", "Residual steam can still cause burns.", "Use heat-resistant gloves.")],
               "Items are sterile and dry; cycle indicator confirms completion.",
               "", [], [{"mistake": "Opening early", "cause": "Forcing lid under pressure", "prevention": "Wait for gauge zero — always."}], 60,
               [(autoclave, "required")], "Mandatory instructor/technician supervision.")
    db.flush()

    # Pre-existing library video 1: exact Active match (English, EXP-PHY-011) - demo of reuse.
    scenes = build_script_scenes(centrifuge, exp1, "en", "standard")
    script1 = VideoScript(equipment_id=centrifuge.id, experiment_id=exp1.id, language="en", version_type="standard", scenes=scenes)
    db.add(script1); db.flush()
    db.expire_all()
    h1 = equipment_safety_hash(centrifuge) + "|" + experiment_safety_hash(exp1)
    v1 = Video(equipment_id=centrifuge.id, experiment_id=exp1.id, language="en", version_type="standard",
               kind="script_only", status="active", script_id=script1.id, duration_seconds=420,
               provider="seed-library", safety_hash_used=h1,
               content_versions_used={"equipment": 1, "experiment": 1})
    db.add(v1); db.flush()
    db.add(VideoSubtitle(video_id=v1.id, language="en", vtt_content=_vtt_from_scenes(scenes, "en")))
    # Pre-existing library video 2: English microscope lesson (similar-offer demo for Urdu requests).
    scenes2 = build_script_scenes(microscope, exp2, "en", "standard")
    script2 = VideoScript(equipment_id=microscope.id, experiment_id=exp2.id, language="en", version_type="standard", scenes=scenes2)
    db.add(script2); db.flush()
    db.expire_all()
    h2 = equipment_safety_hash(microscope) + "|" + experiment_safety_hash(exp2)
    v2 = Video(equipment_id=microscope.id, experiment_id=exp2.id, language="en", version_type="standard",
               kind="script_only", status="active", script_id=script2.id, duration_seconds=380,
               provider="seed-library", safety_hash_used=h2,
               content_versions_used={"equipment": 1, "experiment": 1})
    db.add(v2); db.flush()
    db.add(VideoSubtitle(video_id=v2.id, language="en", vtt_content=_vtt_from_scenes(scenes2, "en")))
    db.commit()
    return "seeded"
