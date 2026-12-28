import os

db_name = os.environ.get("MONGO_DB", "SmartStation")
db_uri = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
