FIELD_PATTERNS = {
    "first_name": {
        "labels": ["first name", "given name", "fname"],
        "names": ["firstName", "first_name", "fname", "applicant.first_name"],
        "config_key": "name",
        "transform": lambda v: v.split()[0] if v else ""
    },
    "last_name": {
        "labels": ["last name", "surname", "family name", "lname"],
        "names": ["lastName", "last_name", "lname", "applicant.last_name"],
        "config_key": "name",
        "transform": lambda v: v.split()[-1] if v and len(v.split()) > 1 else ""
    },
    "full_name": {
        "labels": ["full name", "your name", "name"],
        "names": ["name", "fullName", "full_name", "applicant.name"],
        "config_key": "name",
        "transform": None
    },
    "email": {
        "labels": ["email", "e-mail", "email address"],
        "names": ["email", "emailAddress", "applicant.email", "email_address"],
        "config_key": "email",
        "transform": None
    },
    "phone": {
        "labels": ["phone", "telephone", "mobile", "phone number", "contact number"],
        "names": ["phone", "phoneNumber", "phone_number", "mobile", "applicant.phone"],
        "config_key": "phone",
        "transform": None
    },
    "location": {
        "labels": ["location", "city", "address", "current location"],
        "names": ["location", "city", "address", "currentLocation"],
        "config_key": "location",
        "transform": None
    },
    "linkedin": {
        "labels": ["linkedin", "linkedin url", "linkedin profile"],
        "names": ["linkedin", "linkedinUrl", "linkedin_url", "linkedInProfile"],
        "config_key": "linkedin_url",
        "transform": None
    },
    "website": {
        "labels": ["website", "portfolio", "personal website", "github", "personal site"],
        "names": ["website", "portfolio", "portfolioUrl", "github", "personalWebsite"],
        "config_key": "website",
        "transform": None
    },
    "work_authorization": {
        "labels": ["authorized to work", "work authorization", "legally authorized",
                    "eligible to work", "right to work"],
        "names": ["workAuthorization", "work_auth", "authorized"],
        "config_key": "work_authorized",
        "transform": lambda v: "Yes" if v else "No"
    },
    "sponsorship": {
        "labels": ["sponsorship", "visa sponsorship", "require sponsorship",
                    "need sponsorship", "immigration sponsorship"],
        "names": ["sponsorship", "visaSponsorship", "requireSponsorship"],
        "config_key": "sponsorship_needed",
        "transform": lambda v: "Yes" if v else "No"
    },
    "salary": {
        "labels": ["salary", "compensation", "desired salary", "salary expectation",
                    "expected salary", "pay expectation"],
        "names": ["salary", "desiredSalary", "salary_expectation", "compensation"],
        "config_key": "salary_expectation",
        "transform": None
    },
    "start_date": {
        "labels": ["start date", "available date", "earliest start", "when can you start",
                    "availability"],
        "names": ["startDate", "start_date", "availableDate", "availability"],
        "config_key": "start_date",
        "transform": None
    },
    "experience_years": {
        "labels": ["years of experience", "experience", "years experience",
                    "total experience", "how many years"],
        "names": ["experience", "yearsExperience", "years_experience", "experienceYears"],
        "config_key": "years_experience",
        "transform": None
    },
    "education": {
        "labels": ["education", "degree", "highest education", "educational background"],
        "names": ["education", "degree", "highestDegree", "educationLevel"],
        "config_key": "education",
        "transform": None
    },
    "gender": {
        "labels": ["gender", "gender identity"],
        "names": ["gender", "genderIdentity"],
        "config_key": "custom_answers.gender",
        "transform": None
    },
    "race_ethnicity": {
        "labels": ["race", "ethnicity", "race/ethnicity", "racial background"],
        "names": ["race", "ethnicity", "raceEthnicity"],
        "config_key": "custom_answers.race_ethnicity",
        "transform": None
    },
    "veteran": {
        "labels": ["veteran", "veteran status", "protected veteran"],
        "names": ["veteran", "veteranStatus", "protectedVeteran"],
        "config_key": "custom_answers.veteran_status",
        "transform": None
    },
    "disability": {
        "labels": ["disability", "disability status"],
        "names": ["disability", "disabilityStatus"],
        "config_key": "custom_answers.disability_status",
        "transform": None
    },
    "resume": {
        "labels": ["resume", "cv", "upload resume", "upload cv", "attach resume"],
        "names": ["resume", "cv", "resumeFile", "resume_file", "attachment"],
        "config_key": "__resume_upload__",
        "transform": None
    },
    "cover_letter": {
        "labels": ["cover letter", "covering letter"],
        "names": ["coverLetter", "cover_letter", "coverLetterFile"],
        "config_key": "__skip__",
        "transform": None
    }
}

def get_user_value(config_key: str, user_config: dict) -> str | None:
    if config_key == "__resume_upload__":
        return user_config.get("resume_path", "")
    if config_key == "__skip__":
        return None

    if "." in config_key:
        parts = config_key.split(".")
        val = user_config
        for p in parts:
            if isinstance(val, dict):
                val = val.get(p)
            else:
                return None
        return str(val) if val is not None else None

    return str(user_config.get(config_key, "")) if config_key in user_config else None

def match_field_to_template(label: str, name: str, field_type: str) -> tuple[str | None, str | None]:
    label_lower = label.lower().strip()
    name_lower = name.lower().strip()

    for key, pattern in FIELD_PATTERNS.items():
        for pat_label in pattern["labels"]:
            if pat_label in label_lower:
                return key, pattern["config_key"]
        for pat_name in pattern["names"]:
            if pat_name.lower() == name_lower:
                return key, pattern["config_key"]

    return None, None

def resolve_value(template_key: str, user_config: dict) -> str | None:
    pattern = FIELD_PATTERNS.get(template_key)
    if not pattern:
        return None
    raw = get_user_value(pattern["config_key"], user_config)
    if raw is None:
        return None
    if pattern["transform"]:
        return pattern["transform"](raw)
    return raw
