"""The ONLY module of the web platform that imports `imedrecon` (architecture C.1). The intelligence pipeline is not duplicated or changed here.

P-1 uses it for one read-only fact, the data contract version the installed pipeline speaks. Recognition, analysis and findings arrive in P-2 through the same boundary.
"""


def pipeline_info() -> dict:
    import imedrecon
    return {"schema_version": imedrecon.SCHEMA_VERSION, "analysis_available": False}
