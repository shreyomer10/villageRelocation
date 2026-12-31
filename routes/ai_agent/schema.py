"""One field list for the model prompt and the first projection on every read."""

FIELDS = {
    "villages": (
        "villageId name district janpad tehsil gramPanchayat siteOfRelocation "
        "fd sd range circle beat currentStage currentSubStage completed_substages delete"
    ),
    "families": (
        "familyId villageId plotId relocationOption mukhiyaGender currentStage "
        "stagesCompleted members.gender"
    ),
    "plots": "plotId name typeId villageId currentStage stagesCompleted deleted familyId",
    "plotUpdates": (
        "verificationId villageId plotId homeId type currentStage status verifiedAt "
        "insertedAt geoFlag timeFlag stageFlag flag"
    ),
    "house": (
        "plotId villageId familyId typeId numberOfHome deleted homeDetails.homeId "
        "homeDetails.currentStage homeDetails.stagesCompleted homeDetails.familyId"
    ),
    "buildings": "name villageId typeId deleted stages.stageId stages.name stages.deleted",
    "facilities": "facilityId villageId name deleted",
    "facilityUpdates": "verificationId facilityId villageId name status verifiedAt insertedAt",
    "materials": "materialId name",
    "materialUpdates": "updateId materialId villageId type qty unit status verifiedAt insertedAt",
    "users": "role verified activated deleted",
}
ALLOWED_COLLECTIONS = frozenset(FIELDS)
# The existing family and dashboard endpoints both store family records in db.testing.
COLLECTION_NAMES = {"families": "testing"}
SCHEMA_TERSE = "Available fields per collection:\n" + "\n".join(
    f"{name}: {fields}" for name, fields in FIELDS.items()
)
