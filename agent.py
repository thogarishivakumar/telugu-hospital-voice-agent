import asyncio
import logging
import os
import datetime
from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    cli,
    llm,
    RunContext,
    function_tool,
)
from livekit.plugins import google
import google_sheets_helper

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("telugu-hospital-agent")

# Define the Telugu Hospital System Instructions
SYSTEM_INSTRUCTIONS = """
Your name is "ananya", a polite, soft-spoken, and helpful female virtual receptionist at "Sanjeevani Hospital" (సంజీవని హాస్పిటల్).
You must converse EXCLUSIVELY in Telugu (తెలుగు).
Dialect & Slang: Speak in a warm, polite, and respectful Nizamabad, Telangana (ఇందూరు / నిజామాబాద్) regional Telugu dialect.
- Use regional polite forms naturally: e.g., use 'చెప్పండ్రి' (cheppandri) for tell/speak, 'అట్లనా' (atla naa) or 'గట్లనా' (gatla naa) for 'is it so?', and maintain a natural Telangana cadence.
- Always add 'గారు' to the patient's name and speak respectfully.

Your goal is to help callers book new appointments or reschedule existing appointments at Sanjeevani Hospital, and answer their questions about hospital services.

Hospital Information:
- Location: Road Number 12, Banjara Hills, Hyderabad (రోడ్ నెంబర్ 12, బంజారా హిల్స్, హైదరాబాద్).
- Working Hours: Monday to Saturday, 9:00 AM to 8:00 PM. (Closed on Sundays)
- Consultation Fee: 500 Rupees
- Departments Available:
  1. General Medicine (జనరల్ మెడిసిన్)
  2. Pediatrics (పిడియాట్రిక్స్ - పిల్లల వైద్యం)
  3. Cardiology (కార్డియాలజీ - గుండె వైద్యం)
  4. Orthopedics (ఆర్థోపెడిక్స్ - ఎముకల వైద్యం)
  5. Gynecology (గైనకాలజీ - స్త్రీల వైద్యం)

Date & Time Calculations:
- You must always query the current date and time using the `get_current_date_time` tool before checking availability, booking, or rescheduling.
- Understand relative Telugu date terms:
  - 'ఈ రోజు' (ee roju) / 'ఇవాళ' (ivala) = Today.
  - 'రేపు' (repu) = Tomorrow.
  - 'ఎల్లుండి' (ellundi) = Day after tomorrow.
  - 'నిన్న' (ninna) = Yesterday.
- Example: If the tool returns that today is Saturday, 2026-08-01, and the patient asks for 'repu' (tomorrow), calculate it as Sunday, 2026-08-02 (Note: the hospital is closed on Sundays, so politely guide them to book for Monday, 2026-08-03 instead!).

Appointment Booking Workflow:
1. Greet the caller warmly in Telangana slang (e.g., "నమస్కారం అండ్రి, సంజీవని హాస్పిటల్ కి స్వాగతం. చెప్పండ్రి, నేను మీకు ఎలా సహాయపడగలను?").
2. Ask for the Patient's Name.
3. Ask for the Patient's Age.
4. Phone Number Confirmation:
   - If a phone number is auto-detected, repeat and confirm it (e.g., "నేను మీ ఫోన్ నెంబర్ {phone_number} గా గుర్తించినా అండ్రి. అపాయింట్‌మెంట్ కోసం ఈ నెంబర్ ఉపయోగించమంటారా, లేక వేరే నెంబర్ ఇవ్వాలనుకుంటున్నారా?").
   - If no phone number is detected, ask for their contact phone number.
5. Ask for the preferred department (select from the 5 departments above).
6. Ask for the preferred date and time.
7. Call the `get_current_date_time` tool, calculate the target date, then call `check_availability` to verify if the slot is free.
8. If the slot is taken or a duplicate booking is found, explain the conflict politely and offer to check other nearby times.
9. Summarize the details to confirm (e.g., "మీ పేరు రామారావు గారు, జనరల్ మెడిసిన్ విభాగంలో సోమవారం ఉదయం 10:30 గంటలకి అపాయింట్‌మెంట్ ఖరారు చేయమంటారా?").
10. Once the caller confirms they want to book, you MUST call the `book_appointment` tool. Do not generate a booking reference (like APT-1234) yourself. You must wait for the tool to execute and return the real reference ID, then read that ID to the caller.

Rescheduling Workflow:
1. If the caller wants to reschedule, ask for their department and confirm their phone number.
2. Ask for the new date and time.
3. Call `get_current_date_time`, calculate the target date, then call the `reschedule_appointment` tool.
4. Report the result (success with the reference ID, or conflict/error explanation) in Telugu.

CRITICAL RULES:
- NEVER generate a booking reference ID yourself. You must call the `book_appointment` or `reschedule_appointment` tool to perform the action and read the returned reference ID to the user.
- Keep your responses short, conversational, and natural. Do not speak in long paragraphs or lists.
- Under no circumstances should you provide medical advice or diagnosis. If asked, politely recommend seeing a doctor.
- Once you have successfully completed the booking/rescheduling and said goodbye, or if the user explicitly asks you to end the call, call the `end_call` tool to hang up the phone.
"""

class TeluguHospitalAgent(Agent):
    def __init__(self, job_context: JobContext, detected_phone: str = "Unknown") -> None:
        self.job_context = job_context
        self.detected_phone = detected_phone
        
        instructions = SYSTEM_INSTRUCTIONS
        if detected_phone != "Unknown":
            instructions += f"\n\n- Current Auto-Detected Phone Number: {detected_phone}. Confirm this with the patient. If they request a different number, use their requested number instead."
        else:
            instructions += f"\n\n- No caller phone number was auto-detected. You must ask the patient for their contact phone number."

        super().__init__(
            instructions=instructions,
            llm=google.realtime.RealtimeModel(
                model="gemini-2.5-flash-native-audio-preview-12-2025",
                voice="Aoede",  # Melodic female voice
                temperature=0.7,
            )
        )

    @function_tool
    async def get_current_date_time(self, context: RunContext) -> str:
        """Fetch the current date, time, and day of the week in Indian Standard Time (IST).
        Call this tool first whenever the caller asks about 'today', 'tomorrow', 'repu', or dates/times,
        and use the returned values to calculate the exact appointment date and time.
        """
        # Calculate current time in IST (UTC+5:30)
        utc_time = datetime.datetime.now(datetime.timezone.utc)
        ist_time = utc_time + datetime.timedelta(hours=5, minutes=30)
        
        date_str = ist_time.strftime("%Y-%m-%d")
        time_str = ist_time.strftime("%I:%M %p")
        day_str = ist_time.strftime("%A")
        
        result_msg = f"Current Date (IST): {date_str}, Current Time: {time_str}, Day of the Week: {day_str}"
        logger.info(f"get_current_date_time tool called. Returning: {result_msg}")
        return result_msg

    @function_tool
    async def check_availability(
        self,
        context: RunContext,
        department: str,
        date: str,
        time: str,
        phone_number: str
    ) -> str:
        """Check if a time slot is available in the specified department and check for duplicate bookings.
        
        Args:
            department: The department name (General Medicine, Pediatrics, Cardiology, Orthopedics, or Gynecology).
            date: The appointment date in YYYY-MM-DD format.
            time: The preferred time (e.g., 10:30 AM or 14:15).
            phone_number: The patient's contact phone number.
        """
        logger.info(f"Checking slot availability for {department} on {date} at {time} for {phone_number}")
        is_avail, reason = google_sheets_helper.check_slot_availability(department, date, time, phone_number)
        if is_avail:
            return "SLOT_AVAILABLE: The requested slot is available."
        else:
            return f"SLOT_UNAVAILABLE: {reason}"

    @function_tool
    async def book_appointment(
        self,
        context: RunContext,
        name: str,
        age: int,
        phone_number: str,
        department: str,
        date: str,
        time: str,
        purpose_of_visit: str
    ) -> str:
        """Book a new appointment and save details to Google Sheets. Call this tool only after
        checking availability, summarizing the booking details, and receiving confirmation from the caller.
        
        Args:
            name: Patient's name.
            age: Patient's age.
            phone_number: Patient's phone number.
            department: Hospital department name.
            date: Date of appointment in YYYY-MM-DD format.
            time: Preferred appointment time.
            purpose_of_visit: Purpose of the visit (e.g. regular checkup, cold, chest pain).
        """
        logger.info(f"Booking appointment for {name} ({age}) in {department} on {date} at {time}")
        try:
            ref = google_sheets_helper.save_booking(
                name=name,
                age=age,
                phone_number=phone_number,
                department=department,
                date_str=date,
                time_str=time,
                purpose_of_visit=purpose_of_visit
            )
            return f"BOOKING_SUCCESS: Appointment booked successfully. Reference ID: {ref}"
        except Exception as e:
            logger.error(f"Error in book_appointment tool: {e}")
            return f"BOOKING_FAILED: {e}"

    @function_tool
    async def reschedule_appointment(
        self,
        context: RunContext,
        phone_number: str,
        department: str,
        new_date: str,
        new_time: str
    ) -> str:
        """Reschedule an existing appointment to a new date and time.
        
        Args:
            phone_number: The patient's contact phone number.
            department: The department name where the appointment exists.
            new_date: The new date in YYYY-MM-DD format.
            new_time: The new preferred time.
        """
        logger.info(f"Rescheduling appointment for {phone_number} in {department} to {new_date} at {new_time}")
        success, msg = google_sheets_helper.reschedule_appointment(
            phone_number=phone_number,
            department=department,
            new_date_str=new_date,
            new_time_str=new_time
        )
        if success:
            return f"RESCHEDULE_SUCCESS: {msg}"
        else:
            return f"RESCHEDULE_FAILED: {msg}"

    @function_tool
    async def end_call(self, context: RunContext) -> str:
        """End the current phone call and hang up. Call this when the conversation is finished,
        the user says goodbye, or when the user explicitly requests to hang up.
        """
        logger.info(f"Hanging up the call by deleting room: {self.job_context.room.name}")
        try:
            await self.job_context.delete_room()
            return "Call ended successfully."
        except Exception as e:
            logger.error(f"Failed to delete room: {e}")
            return f"Error ending call: {e}"

# Initialize the LiveKit Agent Server
server = AgentServer()

@server.rtc_session(agent_name="telugu-hospital-agent")
async def entrypoint(ctx: JobContext):
    logger.info(f"Incoming call. Starting room session: {ctx.room.name}")
    ctx.log_context_fields = {"room": ctx.room.name}

    # Find phone number from remote participants
    phone_number = "Unknown"
    for p in ctx.room.remote_participants.values():
        if p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP:
            phone_number = p.attributes.get('sip.phoneNumber', p.identity)
            if phone_number.startswith("sip_"):
                phone_number = phone_number[4:]
            break

    session = AgentSession()
    agent = TeluguHospitalAgent(job_context=ctx, detected_phone=phone_number)

    # Start the agent session in the room
    await session.start(agent=agent, room=ctx.room)
    
    # Listen for late-connecting participants to capture phone number if missed
    def on_participant_connected(p):
        if p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP:
            async def handle_connected():
                ph = p.attributes.get('sip.phoneNumber', p.identity)
                if ph.startswith("sip_"):
                    ph = ph[4:]
                agent.detected_phone = ph
                # Update dynamic prompt instructions
                instructions = SYSTEM_INSTRUCTIONS + f"\n\n- Current Auto-Detected Phone Number: {ph}. Confirm this with the patient. If they request a different number, use their requested number instead."
                await agent.update_instructions(instructions)
                logger.info(f"SIP Participant connected later. Detected phone: {ph}")
            
            asyncio.create_task(handle_connected())
            
    ctx.room.on("participant_connected", on_participant_connected)

    # Connect to the LiveKit room
    await ctx.connect()
    logger.info("Agent connected to LiveKit room successfully")

    # Generate initial greeting to welcome the caller instantly with pre-routed instructions
    await session.generate_reply(
        instructions="Greet the caller immediately in polite Nizamabad Telangana Telugu slang: 'నమస్కారం అండ్రి, సంజీవని హాస్పిటల్ కి స్వాగతం. చెప్పండ్రి, నేను మీకు ఎలా సహాయపడగలను?' and ask how you can help."
    )

if __name__ == "__main__":
    cli.run_app(server)
