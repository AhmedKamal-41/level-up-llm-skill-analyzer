import pytest

from app.job_experience import classify_job_experience


@pytest.mark.parametrize(
    ("title", "text", "expected"),
    [
        ("Software Engineering Intern", "Work with senior engineers.", "intern"),
        ("Software Engineer, New Grad", "Paired with a staff engineer.", "new_grad"),
        ("Software Engineer, University Graduate", "", "new_grad"),
        ("Jr. Software Engineer", "", "junior"),
        ("Intermediate Developer", "", "mid"),
        ("Senior Developer Relations Engineer", "Mentor new grads.", "senior"),
        ("Staff Software Engineer", "", "lead"),
        (
            "Engineering Manager, Ad Infra",
            "2+ years of experience managing engineering teams, "
            "and 5+ years as a hands-on engineer.",
            "lead",
        ),
        ("Associate Director, Engineering", "", "lead"),
        ("Software Engineer II", "", "mid"),
        (
            "Software Developer",
            "Requirements: 0-3 years of software development experience.",
            "junior",
        ),
        ("Systems Engineer", "3+ years of relevant professional experience.", "mid"),
        (
            "Business Systems Engineer, Intelligent Automation",
            "Experience: 6–8 years of integration/automation experience, with hands-on Workato "
            "and Boomi. 1–2 years building AI agents.",
            "senior",
        ),
        (
            "Engineer",
            "Minimum qualifications: 2 years building software. "
            "Nice to have: 6 years of experience.",
            "junior",
        ),
        ("Engineer", "5 years of experience preferred.", None),
        ("Engineer", "4 years as a software developer.", "mid"),
        (
            "Engineer",
            "Our company has 20 years of experience. Requirements: 2 years of experience.",
            "junior",
        ),
        ("Engineer", "Mentor junior engineers. Our product has been online for 10 years.", None),
        ("Engineer", "Work closely with senior engineering leadership.", None),
    ],
)
def test_classify_job_experience(title, text, expected) -> None:
    assert classify_job_experience(title, text) == expected
