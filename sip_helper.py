import asyncio
import os
import argparse
from dotenv import load_dotenv
from livekit import api as livekit_api

# Load environment variables
load_dotenv()

async def create_trunk():
    """Register the Vobiz SIP Outbound Trunk in LiveKit."""
    url = os.getenv("LIVEKIT_URL")
    api_key = os.getenv("LIVEKIT_API_KEY")
    api_secret = os.getenv("LIVEKIT_API_SECRET")

    vobiz_domain = os.getenv("VOBIZ_SIP_DOMAIN")
    vobiz_username = os.getenv("VOBIZ_USERNAME")
    vobiz_password = os.getenv("VOBIZ_PASSWORD")
    vobiz_phone = os.getenv("VOBIZ_PHONE_NUMBER")

    if not all([url, api_key, api_secret, vobiz_domain, vobiz_username, vobiz_password, vobiz_phone]):
        print("Error: Missing required environment variables in .env")
        return None

    # Initialize LiveKit API client
    # Note: url should start with wss:// or https://. The API client expects the HTTP/gRPC endpoint or uses the standard url.
    # Typically, the LiveKit API client handles wss:// by converting it to https:// automatically, or you can pass it directly.
    lk_api = livekit_api.LiveKitAPI(
        url=url,
        api_key=api_key,
        api_secret=api_secret
    )

    print("Registering Vobiz outbound trunk in LiveKit...")
    try:
        trunk_request = livekit_api.CreateSIPOutboundTrunkRequest(
            trunk=livekit_api.SIPOutboundTrunkInfo(
                name="Vobiz Trunk",
                address=vobiz_domain,
                auth_username=vobiz_username,
                auth_password=vobiz_password,
                numbers=[vobiz_phone]
            )
        )
        trunk = await lk_api.sip.create_outbound_trunk(trunk_request)
        print("\nSuccessfully registered trunk!")
        print(f"Trunk ID: {trunk.sip_trunk_id}")
        print(f"Trunk Name: {trunk.name}")
        print("\n>>> Please add this Trunk ID to your .env file as: VOBIZ_SIP_TRUNK_ID=<Trunk ID>")
        return trunk.sip_trunk_id
    except Exception as e:
        print(f"Failed to create trunk: {e}")
        return None
    finally:
        await lk_api.aclose()

async def make_outbound_call(trunk_id: str, to_number: str, room_name: str = "telugu-call-room"):
    """Trigger an outbound call using the LiveKit SIP Outbound Trunk."""
    url = os.getenv("LIVEKIT_URL")
    api_key = os.getenv("LIVEKIT_API_KEY")
    api_secret = os.getenv("LIVEKIT_API_SECRET")

    if not all([url, api_key, api_secret]):
        print("Error: Missing required LiveKit environment variables in .env")
        return

    lk_api = livekit_api.LiveKitAPI(
        url=url,
        api_key=api_key,
        api_secret=api_secret
    )

    print(f"Initiating call to {to_number} using Trunk {trunk_id}...")
    try:
        # Dispatch the agent to the call room first
        print(f"Dispatching agent 'telugu-hospital-agent' to room '{room_name}'...")
        dispatch = await lk_api.agent_dispatch.create_dispatch(
            livekit_api.CreateAgentDispatchRequest(
                agent_name="telugu-hospital-agent",
                room=room_name,
                metadata=to_number
            )
        )
        print(f"Agent dispatch created: {dispatch.id}")

        participant_request = livekit_api.CreateSIPParticipantRequest(
            sip_trunk_id=trunk_id,
            sip_call_to=to_number,
            room_name=room_name
        )
        participant = await lk_api.sip.create_sip_participant(participant_request)
        print("\nOutbound call triggered successfully!")
        print(f"SIP Call ID: {participant.sip_call_id}")
        print(f"Participant ID: {participant.participant_id}")
        print(f"Participant Identity: {participant.participant_identity}")
        print(f"Room Name: {participant.room_name}")
    except Exception as e:
        print(f"Failed to trigger outbound call: {e}")
    finally:
        await lk_api.aclose()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LiveKit + Vobiz SIP Telephony Helper")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Subparser for creating trunk
    subparsers.add_parser("setup-trunk", help="Register Vobiz outbound trunk in LiveKit")

    # Subparser for making a call
    call_parser = subparsers.add_parser("call", help="Initiate outbound call")
    call_parser.add_argument("--to", required=True, help="Destination phone number in E.164 format (e.g. +91XXXXXXXXXX)")
    call_parser.add_argument("--trunk-id", help="SIP Outbound Trunk ID (defaults to VOBIZ_SIP_TRUNK_ID from .env)")
    call_parser.add_argument("--room", default="telugu-call-room", help="LiveKit room name (default: telugu-call-room)")

    args = parser.parse_args()

    if args.command == "setup-trunk":
        asyncio.run(create_trunk())
    elif args.command == "call":
        # Determine trunk ID
        t_id = args.trunk_id or os.getenv("VOBIZ_SIP_TRUNK_ID")
        if not t_id:
            print("Error: No Trunk ID specified. Provide --trunk-id or set VOBIZ_SIP_TRUNK_ID in .env")
        else:
            asyncio.run(make_outbound_call(t_id, args.to, args.room))
