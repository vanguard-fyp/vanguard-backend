import os
from supabase import create_client

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_ROLE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]

supabase = create_client(
    SUPABASE_URL,
    SUPABASE_SERVICE_ROLE_KEY
)

users = [
    {
        "email": "rosli@nadma.gov.my",
        "password": "rosli123",
        "name": "Dato' Ir. Ahmad Rosli",
        "role": "NADMA Lead Officer",
    },
    {
        "email": "ahmad.razif@nadma.gov.my",
        "password": "razif123",
        "name": "Col. Ahmad Razif",
        "role": "Disaster Management Officer",
    },
    {
        "email": "testadmin@gmail.com",
        "password": "testadmin123",
        "name": "TEST ADMIN",
        "role": "Disaster Management Officer",
    },
]

for user in users:
    try:
        result = supabase.auth.admin.create_user({
            "email": user["email"],
            "password": user["password"],
            "email_confirm": True,
            "user_metadata": {
                "name": user["name"],
                "role": user["role"],
            },
        })

        print(f"Created: {user['email']}")
        print(f"UUID: {result.user.id}")

    except Exception as e:
        print(f"Failed: {user['email']}")
        print(e)