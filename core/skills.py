"""Required-skill extraction from free-form job text.

A curated vocabulary of common technology / business skills is matched against
the job title and description using word-boundary aware regular expressions.
Matching is intentionally conservative (case-insensitive, canonical casing
returned) to avoid noise.
"""

from __future__ import annotations

import re

# Curated skill vocabulary (canonical casing preserved).
_SKILLS: tuple[str, ...] = (
    # Languages
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Golang", "Rust",
    "Ruby", "PHP", "Swift", "Kotlin", "Scala", "Perl", "R", "MATLAB", "Dart",
    "SQL", "NoSQL", "Bash", "PowerShell", "VBA", "Groovy", "Elixir",
    # Frontend
    "React", "Next.js", "Vue", "Angular", "Svelte", "HTML", "CSS", "SASS",
    "Tailwind", "Redux", "jQuery", "Webpack", "Bootstrap",
    # Backend / APIs
    "Node.js", "Express", "Django", "Flask", "FastAPI", "Spring", "Spring Boot",
    ".NET", "ASP.NET", "Laravel", "Rails", "GraphQL", "REST", "gRPC", "Microservices",
    # Data / ML / AI
    "Pandas", "NumPy", "SciPy", "Scikit-learn", "TensorFlow", "PyTorch", "Keras",
    "Machine Learning", "Deep Learning", "NLP", "Computer Vision", "LLM",
    "Data Analysis", "Data Engineering", "ETL", "Airflow", "Spark", "Hadoop",
    "Kafka", "Databricks", "Snowflake", "dbt", "Tableau", "Power BI", "Looker",
    # Cloud / DevOps
    "AWS", "Azure", "GCP", "Google Cloud", "Docker", "Kubernetes", "Terraform",
    "Ansible", "Jenkins", "GitHub Actions", "GitLab CI", "CI/CD", "Linux",
    "Git", "Helm", "Prometheus", "Grafana", "Serverless",
    # Databases
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch", "Oracle",
    "SQL Server", "DynamoDB", "Cassandra", "SQLite",
    # Business / general
    "Agile", "Scrum", "Jira", "Confluence", "Excel", "Salesforce", "SAP",
    "SEO", "Digital Marketing", "Project Management", "Product Management",
    "Communication", "Leadership", "Data Structures", "Algorithms",
    "Unit Testing", "TDD", "Selenium", "Pytest",
)

# Pre-compile a boundary-aware pattern for every skill.
# (?<![\w+#]) / (?![\w+#]) keeps "C++"/"C#" intact while preventing partial
# matches inside larger words (e.g. "python3" won't match "Python").
_SKILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (skill, re.compile(rf"(?<![\w+#]){re.escape(skill)}(?![\w+#])", re.IGNORECASE))
    for skill in _SKILLS
]


def extract_skills(*texts: str) -> list[str]:
    """Return the sorted, de-duplicated list of skills found in ``texts``."""
    haystack = "\n".join(t for t in texts if t)
    if not haystack:
        return []

    found: set[str] = set()
    for canonical, pattern in _SKILL_PATTERNS:
        if pattern.search(haystack):
            found.add(canonical)

    # Preserve the canonical ordering defined in _SKILLS for deterministic output.
    return [skill for skill in _SKILLS if skill in found]
