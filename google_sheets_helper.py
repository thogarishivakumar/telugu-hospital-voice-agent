import os
import datetime
import random
import re
import argparse
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from dotenv import load_dotenv

# Define Scopes for Google Sheets API
SCOPES = ['https://www.googleapis.com/auth/spreadsheets']

# Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# OAuth client for the Sheets API. Download it from Google Cloud Console
# (APIs & Services -> Credentials -> OAuth client ID -> Desktop app), drop it in
# this folder as client_secret_*.json, or point GOOGLE_CLIENT_SECRET_FILE at it.
client_secret_files = [f for f in os.listdir(BASE_DIR) if f.startswith("client_secret_") and f.endswith(".json")]
if client_secret_files:
    CLIENT_SECRET_FILE = os.path.join(BASE_DIR, client_secret_files[0])
else:
    CLIENT_SECRET_FILE = os.environ.get("GOOGLE_CLIENT_SECRET_FILE", os.path.join(BASE_DIR, "client_secret.json"))
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")
ENV_FILE = os.path.join(BASE_DIR, ".env")

def get_credentials():
    """Gets valid user credentials from storage or runs the OAuth flow."""
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRET_FILE):
                raise FileNotFoundError(f"Google Client Secret file not found at: {CLIENT_SECRET_FILE}")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
            creds = flow.run_local_server(host='localhost', port=8080)
        
        # Save credentials for the next run
        with open(TOKEN_FILE, 'w') as token:
            token.write(creds.to_json())
            
    return creds

def get_sheets_service():
    """Builds and returns the Google Sheets API service."""
    creds = get_credentials()
    return build('sheets', 'v4', credentials=creds)

def parse_time(time_str):
    """Parse a time string (12-hour or 24-hour format) to minutes since midnight."""
    time_str = time_str.strip().upper()
    # Normalize multiple spaces
    time_str = re.sub(r'\s+', ' ', time_str)
    
    # Try "10:30 AM" or "10:30PM" or "10:30"
    match = re.match(r'^(\d{1,2}):(\d{2})\s*(AM|PM)?$', time_str)
    if match:
        hours = int(match.group(1))
        minutes = int(match.group(2))
        period = match.group(3)
        if period:
            if period == "PM" and hours < 12:
                hours += 12
            elif period == "AM" and hours == 12:
                hours = 0
        return hours * 60 + minutes
        
    # Try "10 AM" or "10PM"
    match = re.match(r'^(\d{1,2})\s*(AM|PM)$', time_str)
    if match:
        hours = int(match.group(1))
        period = match.group(2)
        if period == "PM" and hours < 12:
            hours += 12
        elif period == "AM" and hours == 12:
            hours = 0
        return hours * 60
        
    # Try just "10" or "14"
    match = re.match(r'^(\d{1,2})$', time_str)
    if match:
        hours = int(match.group(1))
        return hours * 60
        
    raise ValueError(f"Invalid time format: {time_str}")

def check_slot_availability(department, date_str, time_str, phone_number):
    """Checks if a time slot is available in the specified department.
    Also checks if this phone number already has a booking in the same department on the same day.
    
    Returns (is_available, reason)
    """
    load_dotenv(ENV_FILE)
    spreadsheet_id = os.getenv("GOOGLE_SPREADSHEET_ID")
    if not spreadsheet_id:
        return False, "Google Spreadsheet ID is not set."
        
    try:
        service = get_sheets_service()
        # Fetch columns: Booking Ref(A), Name(B), Age(C), Phone(D), Dept(E), Date(F), Time(G)
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range="Sheet1!A2:G"
        ).execute()
        rows = result.get('values', [])
    except Exception as e:
        return False, f"Failed to read spreadsheet: {e}"

    # Parse target booking time
    try:
        target_time_mins = parse_time(time_str)
    except ValueError as e:
        return False, str(e)

    # Normalize phone numbers for comparison (remove spaces, symbols)
    def normalize_phone(ph):
        return re.sub(r'\D', '', ph)

    normalized_target_phone = normalize_phone(phone_number)

    for i, row in enumerate(rows):
        if len(row) < 7:
            continue
            
        row_phone = normalize_phone(row[3])
        row_dept = row[4].strip().lower()
        row_date = row[5].strip()
        row_time = row[6].strip()

        # Check Duplicate: Same patient phone + Same department + Same date
        if row_phone == normalized_target_phone and row_dept == department.strip().lower() and row_date == date_str.strip():
            return False, f"Duplicate booking: Patient already has an appointment in {department} on {date_str} (Ref: {row[0]})."

        # Check Collision: Same department + Same date + Overlapping 30-min window
        if row_dept == department.strip().lower() and row_date == date_str.strip():
            try:
                row_time_mins = parse_time(row_time)
                # Overlap check: less than 30 minutes difference
                if abs(target_time_mins - row_time_mins) < 30:
                    return False, f"Time collision: The slot at {row_time} is already booked in {department} (requires 30 min spacing)."
            except ValueError:
                # If existing row time cannot be parsed, skip overlap check for it but log it
                continue

    return True, "Slot is available."

def save_booking(name, age, phone_number, department, date_str, time_str, purpose_of_visit):
    """Saves a new appointment booking to the Google Sheet."""
    load_dotenv(ENV_FILE)
    spreadsheet_id = os.getenv("GOOGLE_SPREADSHEET_ID")
    if not spreadsheet_id:
        raise ValueError("Google Spreadsheet ID is not set in environment.")

    # Generate a random 4-digit booking reference
    booking_ref = f"APT-{random.randint(1000, 9999)}"
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    values = [[
        booking_ref,
        name.strip(),
        str(age).strip(),
        phone_number.strip(),
        department.strip(),
        date_str.strip(),
        time_str.strip(),
        purpose_of_visit.strip(),
        timestamp
    ]]

    try:
        service = get_sheets_service()
        body = {'values': values}
        service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range="Sheet1!A2",
            valueInputOption="USER_ENTERED",
            body=body
        ).execute()
        return booking_ref
    except Exception as e:
        raise RuntimeError(f"Failed to write to Google Sheets: {e}")

def reschedule_appointment(phone_number, department, new_date_str, new_time_str):
    """Finds the most recent appointment for the patient in the department and reschedules it to the new slot.
    
    Returns (success, result_message)
    """
    load_dotenv(ENV_FILE)
    spreadsheet_id = os.getenv("GOOGLE_SPREADSHEET_ID")
    if not spreadsheet_id:
        return False, "Google Spreadsheet ID is not set."

    # 1. Check availability for the new slot
    is_avail, reason = check_slot_availability(department, new_date_str, new_time_str, phone_number)
    
    # If the slot is unavailable, but the conflict is the patient's OWN booking (e.g. same day duplicate or overlap with self),
    # we can allow it because they are replacing their own booking!
    # Let's see: we want to find the patient's existing row first.
    try:
        service = get_sheets_service()
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range="Sheet1!A2:G"
        ).execute()
        rows = result.get('values', [])
    except Exception as e:
        return False, f"Failed to read spreadsheet: {e}"

    def normalize_phone(ph):
        return re.sub(r'\D', '', ph)
    target_phone_norm = normalize_phone(phone_number)
    target_dept_norm = department.strip().lower()

    # Find the most recent appointment for this patient in this department (search from the bottom)
    found_row_idx = -1
    booking_ref = ""
    for idx in range(len(rows) - 1, -1, -1):
        row = rows[idx]
        if len(row) < 7:
            continue
        row_phone = normalize_phone(row[3])
        row_dept = row[4].strip().lower()
        if row_phone == target_phone_norm and row_dept == target_dept_norm:
            found_row_idx = idx + 2  # +2 because rows are A2-indexed and 1-based in sheets (header is row 1)
            booking_ref = row[0]
            break

    if found_row_idx == -1:
        return False, f"No existing appointment found for {phone_number} in {department} department."

    # Re-run availability check ignoring the existing appointment at found_row_idx
    # Parse target booking time
    try:
        target_time_mins = parse_time(new_time_str)
    except ValueError as e:
        return False, str(e)

    for idx, row in enumerate(rows):
        # Skip the patient's own row that is being rescheduled
        if idx + 2 == found_row_idx:
            continue
        if len(row) < 7:
            continue

        row_phone = normalize_phone(row[3])
        row_dept = row[4].strip().lower()
        row_date = row[5].strip()
        row_time = row[6].strip()

        # Check Duplicate: Same patient phone + Same department + Same date (excluding self)
        if row_phone == target_phone_norm and row_dept == target_dept_norm and row_date == new_date_str.strip():
            return False, f"Duplicate booking: Patient already has another appointment in {department} on {new_date_str} (Ref: {row[0]})."

        # Check Collision: Same department + Same date + Overlapping 30-min window (excluding self)
        if row_dept == target_dept_norm and row_date == new_date_str.strip():
            try:
                row_time_mins = parse_time(row_time)
                if abs(target_time_mins - row_time_mins) < 30:
                    return False, f"Time collision: The slot at {row_time} is already booked in {department}."
            except ValueError:
                continue

    # 2. Update the sheet row cells
    try:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        body = {
            'values': [[new_date_str.strip(), new_time_str.strip()]]
        }
        # Update F (Date) and G (Time)
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"Sheet1!F{found_row_idx}:G{found_row_idx}",
            valueInputOption="USER_ENTERED",
            body=body
        ).execute()

        # Also update the timestamp cell (I) to show when it was modified
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"Sheet1!I{found_row_idx}",
            valueInputOption="USER_ENTERED",
            body={'values': [[f"Rescheduled on {timestamp}"]]}
        ).execute()

        return True, f"Successfully rescheduled appointment to {new_date_str} at {new_time_str}. Reference: {booking_ref}"
    except Exception as e:
        return False, f"Failed to update sheet: {e}"

def setup_auth():
    """Performs the one-time interactive OAuth setup and auto-creates the sheet if needed."""
    print("Initiating Google Sheets Authentication Flow...")
    try:
        creds = get_credentials()
        service = build('sheets', 'v4', credentials=creds)
        print("Authentication successful!")
    except Exception as e:
        print(f"Authentication failed: {e}")
        return

    # Check for existing Google Spreadsheet ID in .env
    load_dotenv(ENV_FILE)
    spreadsheet_id = os.getenv("GOOGLE_SPREADSHEET_ID")
    
    if not spreadsheet_id:
        print("No GOOGLE_SPREADSHEET_ID found in .env. Creating a new Google Sheet...")
        try:
            spreadsheet_body = {
                'properties': {
                    'title': 'Sanjeevani Hospital Appointments'
                }
            }
            sheet = service.spreadsheets().create(body=spreadsheet_body, fields='spreadsheetId').execute()
            spreadsheet_id = sheet.get('spreadsheetId')
            print(f"Google Sheet created successfully! ID: {spreadsheet_id}")
            
            # Setup headers
            headers = ["Booking Ref", "Name", "Age", "Phone Number", "Department", "Appointment Date", "Appointment Time", "Purpose of Visit", "Booking Timestamp"]
            body = {'values': [headers]}
            service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range="Sheet1!A1",
                valueInputOption="USER_ENTERED",
                body=body
            ).execute()
            print("Spreadsheet headers written successfully.")

            # Update .env file
            env_content = ""
            if os.path.exists(ENV_FILE):
                with open(ENV_FILE, 'r') as f:
                    env_content = f.read()
            
            # If spreadsheet ID key is already there, replace it, else append it
            if "GOOGLE_SPREADSHEET_ID=" in env_content:
                env_content = re.sub(r'GOOGLE_SPREADSHEET_ID=.*', f'GOOGLE_SPREADSHEET_ID={spreadsheet_id}', env_content)
            else:
                env_content += f"\nGOOGLE_SPREADSHEET_ID={spreadsheet_id}"
            
            with open(ENV_FILE, 'w') as f:
                f.write(env_content.strip() + "\n")
            print("Updated .env file with GOOGLE_SPREADSHEET_ID.")
            
        except Exception as e:
            print(f"Failed to create Google Sheet: {e}")
            return
    else:
        print(f"Using existing Google Spreadsheet ID: {spreadsheet_id}")

    print(f"Spreadsheet URL: https://docs.google.com/spreadsheets/d/{spreadsheet_id}")
    print("Google Sheets setup completed successfully!")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Google Sheets Integration Setup")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("setup-auth", help="Authenticate and create Google Sheet")
    
    args = parser.parse_args()
    if args.command == "setup-auth":
        setup_auth()
