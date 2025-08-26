from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from datetime import datetime, timedelta
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient
from typing import List, Dict
from apscheduler.schedulers.background import BackgroundScheduler
import smtplib
from email.mime.text import MIMEText
import logging

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client = MongoClient("mongodb://localhost:27017/")
db = client["study_scheduler"]
users_collection = db["users"]
schedules_collection = db["schedules"]

# Setup logging
logging.basicConfig(level=logging.INFO, filename="scheduler.log", format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Setup scheduler for notifications
scheduler = BackgroundScheduler()
scheduler.start()

class Topic(BaseModel):
    name: str
    priority: int = 1  # 1 (low) to 5 (high)
    duration: int = 50  # Estimated minutes

class RegisterRequest(BaseModel):
    user_email: str
    password: str
    confirm_password: str

class LoginRequest(BaseModel):
    user_email: str
    password: str

class ScheduleRequest(BaseModel):
    user_email: str
    name: str
    subject: str
    topics: List[Topic]
    start_date: str
    end_date: str
    focus_period: int = 50
    short_break: int = 10
    long_break: int = 30
    lunch_time: str = "13:00"
    lunch_duration: int = 60
    dinner_time: str = "20:00"
    dinner_duration: int = 60
    sleep_time: str = "22:00"
    sleep_duration: int = 540
    start_time_daily: str = "09:00"

class UpdateStatusRequest(BaseModel):
    user_email: str
    topic: str
    start_time: str
    status: str

def validate_dates(date_str: str) -> datetime:
    try:
        return datetime.strptime(date_str, "%d-%m-%Y")
    except ValueError:
        logger.error(f"Invalid date format: {date_str}")
        raise HTTPException(status_code=400, detail="Invalid date format. Use DD-MM-YYYY.")

def validate_time(time_str: str) -> datetime:
    try:
        return datetime.strptime(time_str, "%H:%M")
    except ValueError:
        logger.error(f"Invalid time format: {time_str}")
        raise HTTPException(status_code=400, detail="Invalid time format. Use HH:MM.")

def send_reminder(email: str, task: str, start_time: str):
    logger.info(f"Reminder scheduled for {email}: {task} at {start_time}")
    # Uncomment and configure the following to enable email reminders
    """
    try:
        msg = MIMEText(f"Reminder: {task} starts at {start_time}")
        msg["Subject"] = "Study Schedule Reminder"
        msg["From"] = "scheduler@example.com"
        msg["To"] = email
        with smtplib.SMTP("smtp.example.com") as server:
            server.login("username", "password")
            server.send_message(msg)
        logger.info(f"Sent reminder to {email} for {task} at {start_time}")
    except Exception as e:
        logger.error(f"Failed to send reminder to {email}: {str(e)}")
    """

def distribute_topics(topics: List[Topic], total_days: int, total_study_time: int) -> List[List[Topic]]:
    """
    Distribute topics evenly across all days based on priority.
    """
    if not topics or total_days <= 0:
        return [[] for _ in range(total_days)]

    sorted_topics = sorted(topics, key=lambda x: x.priority, reverse=True)
    distributed_topics = [[] for _ in range(total_days)]
    topic_index = 0
    total_topics = len(topics)

    # Distribute topics in a round-robin fashion to ensure each day gets some topics
    for i in range(total_topics):
        day_index = i % total_days  # Cycle through days
        distributed_topics[day_index].append(sorted_topics[topic_index])
        topic_index += 1

    # If there are remaining days with no topics, cycle through the topics again
    for day in range(total_days):
        if not distributed_topics[day]:  # If a day has no topics
            distributed_topics[day].append(sorted_topics[topic_index % total_topics])
            topic_index += 1

    logger.info(f"Distributed topics: {[len(day_topics) for day_topics in distributed_topics]} topics per day")
    return distributed_topics

def generate_full_day_schedule(start_time: datetime, topics: List[Topic], config: dict) -> List[Dict[str, str]]:
    """
    Generate a schedule for a single day, ensuring breaks and sleep are included.
    """
    schedule = []
    try:
        daily_start = validate_time(config["start_time_daily"])
        current_time = start_time.replace(hour=daily_start.hour, minute=daily_start.minute)
        lunch_start = validate_time(config["lunch_time"])
        lunch_end = start_time.replace(hour=lunch_start.hour, minute=lunch_start.minute) + timedelta(minutes=config["lunch_duration"])
        dinner_start = validate_time(config["dinner_time"])
        dinner_end = start_time.replace(hour=dinner_start.hour, minute=dinner_start.minute) + timedelta(minutes=config["dinner_duration"])
        sleep_start = validate_time(config["sleep_time"])
        sleep_end = start_time.replace(hour=sleep_start.hour, minute=sleep_start.minute) + timedelta(minutes=config["sleep_duration"])
        topics_index = 0

        # Validate time order
        if lunch_start.hour * 60 + lunch_start.minute <= daily_start.hour * 60 + daily_start.minute:
            raise HTTPException(status_code=400, detail="lunch_time must be after start_time_daily")
        if dinner_start.hour * 60 + dinner_start.minute <= lunch_start.hour * 60 + lunch_start.minute:
            raise HTTPException(status_code=400, detail="dinner_time must be after lunch_time")
        if sleep_start.hour * 60 + sleep_start.minute <= dinner_start.hour * 60 + dinner_start.minute:
            raise HTTPException(status_code=400, detail="sleep_time must be after dinner_time")

        # Morning session
        lunch_boundary = start_time.replace(hour=lunch_start.hour, minute=lunch_start.minute)
        while current_time < lunch_boundary:
            if topics:
                duration = topics[topics_index % len(topics)].duration
                study_end_time = current_time + timedelta(minutes=duration)
                if study_end_time > lunch_boundary:
                    study_end_time = lunch_boundary
                    duration = int((study_end_time - current_time).total_seconds() / 60)
                if duration > 0:
                    schedule.append({
                        "topic": topics[topics_index % len(topics)].name,
                        "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
                        "end_time": study_end_time.strftime("%d-%m-%Y %H:%M"),
                        "status": "Pending"
                    })
                current_time = study_end_time
                topics_index += 1

                if current_time < lunch_boundary:
                    break_duration = config["long_break"] if topics_index % 2 == 0 else config["short_break"]
                    break_end_time = current_time + timedelta(minutes=break_duration)
                    if break_end_time > lunch_boundary:
                        break_end_time = lunch_boundary
                    schedule.append({
                        "topic": "Long Break" if topics_index % 2 == 0 else "Short Break",
                        "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
                        "end_time": break_end_time.strftime("%d-%m-%Y %H:%M"),
                        "status": "N/A"
                    })
                    current_time = break_end_time
            else:
                current_time = lunch_boundary

        # Lunch Break
        schedule.append({
            "topic": "Lunch Break",
            "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
            "end_time": lunch_end.strftime("%d-%m-%Y %H:%M"),
            "status": "N/A"
        })
        current_time = lunch_end

        # Afternoon session
        dinner_boundary = start_time.replace(hour=dinner_start.hour, minute=dinner_start.minute)
        while current_time < dinner_boundary:
            if topics:
                duration = topics[topics_index % len(topics)].duration
                study_end_time = current_time + timedelta(minutes=duration)
                if study_end_time > dinner_boundary:
                    study_end_time = dinner_boundary
                    duration = int((study_end_time - current_time).total_seconds() / 60)
                if duration > 0:
                    schedule.append({
                        "topic": topics[topics_index % len(topics)].name,
                        "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
                        "end_time": study_end_time.strftime("%d-%m-%Y %H:%M"),
                        "status": "Pending"
                    })
                current_time = study_end_time
                topics_index += 1

                if current_time < dinner_boundary:
                    break_duration = config["long_break"] if topics_index % 2 == 0 else config["short_break"]
                    break_end_time = current_time + timedelta(minutes=break_duration)
                    if break_end_time > dinner_boundary:
                        break_end_time = dinner_boundary
                    schedule.append({
                        "topic": "Long Break" if topics_index % 2 == 0 else "Short Break",
                        "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
                        "end_time": break_end_time.strftime("%d-%m-%Y %H:%M"),
                        "status": "N/A"
                    })
                    current_time = break_end_time
            else:
                current_time = dinner_boundary

        # Dinner Break
        schedule.append({
            "topic": "Dinner Break",
            "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
            "end_time": dinner_end.strftime("%d-%m-%Y %H:%M"),
            "status": "N/A"
        })
        current_time = dinner_end

        # Evening session
        sleep_boundary = start_time.replace(hour=sleep_start.hour, minute=sleep_start.minute)
        while current_time < sleep_boundary:
            if topics:
                duration = topics[topics_index % len(topics)].duration
                study_end_time = current_time + timedelta(minutes=duration)
                if study_end_time > sleep_boundary:
                    study_end_time = sleep_boundary
                    duration = int((study_end_time - current_time).total_seconds() / 60)
                if duration > 0:
                    schedule.append({
                        "topic": topics[topics_index % len(topics)].name,
                        "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
                        "end_time": study_end_time.strftime("%d-%m-%Y %H:%M"),
                        "status": "Pending"
                    })
                current_time = study_end_time
                topics_index += 1
            else:
                current_time = sleep_boundary

        # Sleep
        schedule.append({
            "topic": "Sleep",
            "start_time": current_time.strftime("%d-%m-%Y %H:%M"),
            "end_time": sleep_end.strftime("%d-%m-%Y %H:%M"),
            "status": "N/A"
        })

        schedule.sort(key=lambda x: datetime.strptime(x["start_time"], "%d-%m-%Y %H:%M"))
        logger.info(f"Generated schedule for {start_time.strftime('%d-%m-%Y')}: {len(schedule)} entries")
        return schedule
    except Exception as e:
        logger.error(f"Error in generate_full_day_schedule: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to generate daily schedule: {str(e)}")

@app.post("/register")
def register(request: RegisterRequest):
    logger.info(f"Registering user {request.user_email}")
    if request.password != request.confirm_password:
        logger.error("Passwords do not match")
        raise HTTPException(status_code=400, detail="Passwords do not match")
    if users_collection.find_one({"user_email": request.user_email}):
        logger.error(f"User {request.user_email} already registered")
        raise HTTPException(status_code=400, detail="User already registered")
    users_collection.insert_one({"user_email": request.user_email, "password": request.password})
    logger.info(f"User {request.user_email} registered successfully")
    return {"message": "User registered successfully"}

@app.post("/login")
def login(request: LoginRequest):
    logger.info(f"Login attempt for {request.user_email}")
    user = users_collection.find_one({"user_email": request.user_email})
    if not user:
        logger.error(f"User {request.user_email} not found")
        raise HTTPException(status_code=400, detail="User not found, please register")
    if request.password != user["password"]:
        logger.error(f"Incorrect password for {request.user_email}")
        raise HTTPException(status_code=401, detail="Incorrect password")
    logger.info(f"User {request.user_email} logged in successfully")
    return {"message": "Login successful", "user_email": request.user_email}

@app.post("/schedule")
def create_schedule(request: ScheduleRequest):
    logger.info(f"Creating schedule for {request.user_email}")
    try:
        user = users_collection.find_one({"user_email": request.user_email})
        if not user:
            logger.error(f"User {request.user_email} not registered")
            raise HTTPException(status_code=400, detail="User not registered")

        if not request.topics:
            logger.error("No topics provided")
            raise HTTPException(status_code=400, detail="No topics provided")

        start_date = validate_dates(request.start_date)
        end_date = validate_dates(request.end_date)
        total_days = (end_date - start_date).days + 1
        if total_days <= 0:
            logger.error("End date before start date")
            raise HTTPException(status_code=400, detail="End date must be on or after start date")

        # Calculate total study time (excluding breaks)
        daily_start = validate_time(request.start_time_daily)
        lunch_start = validate_time(request.lunch_time)
        dinner_start = validate_time(request.dinner_time)
        sleep_start = validate_time(request.sleep_time)
        total_study_time = total_days * (
            (lunch_start.hour * 60 + lunch_start.minute - daily_start.hour * 60 - daily_start.minute) +
            (dinner_start.hour * 60 + dinner_start.minute - lunch_start.hour * 60 - lunch_start.minute - request.lunch_duration) +
            (sleep_start.hour * 60 + sleep_start.minute - dinner_start.hour * 60 - dinner_start.minute - request.dinner_duration)
        )

        if total_study_time <= 0:
            logger.error("Invalid time configuration: total study time is negative or zero")
            raise HTTPException(status_code=400, detail="Invalid time configuration: total study time must be positive")

        distributed_topics = distribute_topics(request.topics, total_days, total_study_time)
        config = {
            "focus_period": request.focus_period,
            "short_break": request.short_break,
            "long_break": request.long_break,
            "lunch_time": request.lunch_time,
            "lunch_duration": request.lunch_duration,
            "dinner_time": request.dinner_time,
            "dinner_duration": request.dinner_duration,
            "sleep_time": request.sleep_time,
            "sleep_duration": request.sleep_duration,
            "start_time_daily": request.start_time_daily
        }

        full_schedule = []
        for day in range(total_days):
            daily_start_time = start_date + timedelta(days=day)
            logger.info(f"Generating schedule for day {daily_start_time.strftime('%d-%m-%Y')} with {len(distributed_topics[day])} topics")
            daily_schedule = generate_full_day_schedule(daily_start_time, distributed_topics[day], config)
            full_schedule.extend(daily_schedule)

        # Schedule reminders
        for item in full_schedule:
            if item["status"] != "N/A":
                start = datetime.strptime(item["start_time"], "%d-%m-%Y %H:%M")
                scheduler.add_job(send_reminder, "date", run_date=start - timedelta(minutes=5), args=[request.user_email, item["topic"], item["start_time"]])

        schedules_collection.insert_one({
            "user_email": request.user_email,
            "name": request.name,
            "subject": request.subject,
            "topics": [topic.dict() for topic in request.topics],
            "schedule": full_schedule,
            "config": config
        })
        logger.info(f"Schedule created for {request.user_email} with {len(full_schedule)} entries")
        return {"message": "Schedule created successfully", "schedule": full_schedule}
    except Exception as e:
        logger.exception(f"Failed to create schedule for {request.user_email}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")

@app.get("/get_schedule")
def get_schedule(user_email: str):
    logger.info(f"Fetching schedule for {user_email}")
    user_schedules = list(schedules_collection.find({"user_email": user_email}, {"_id": 0}))
    if not user_schedules:
        logger.error(f"No schedule found for {user_email}")
        raise HTTPException(status_code=400, detail="No schedule found for this user")
    schedules_by_subject = {}
    for schedule in user_schedules:
        subject = schedule["subject"]
        if subject not in schedules_by_subject:
            schedules_by_subject[subject] = []
        schedules_by_subject[subject].append(schedule)
    logger.info(f"Schedule fetched for {user_email}")
    return {"schedules_by_subject": schedules_by_subject}

@app.get("/progress")
def get_progress(user_email: str):
    logger.info(f"Fetching progress for {user_email}")
    schedules = list(schedules_collection.find({"user_email": user_email}, {"_id": 0}))
    if not schedules:
        logger.error(f"No schedules found for progress calculation for {user_email}")
        raise HTTPException(status_code=400, detail="No schedules found for this user")
    total_tasks = 0
    completed_tasks = 0
    by_subject = {}
    for schedule in schedules:
        for item in schedule["schedule"]:
            if item["status"] != "N/A":
                total_tasks += 1
                if item["status"] == "Completed":
                    completed_tasks += 1
                subject = schedule["subject"]
                by_subject.setdefault(subject, {"total": 0, "completed": 0})
                by_subject[subject]["total"] += 1
                if item["status"] == "Completed":
                    by_subject[subject]["completed"] += 1
    result = {
        "overall": {"total": total_tasks, "completed": completed_tasks, "percent": (completed_tasks / total_tasks * 100) if total_tasks > 0 else 0},
        "by_subject": {k: {"total": v["total"], "completed": v["completed"], "percent": (v["completed"] / v["total"] * 100) if v["total"] > 0 else 0} for k, v in by_subject.items()}
    }
    logger.info(f"Progress calculated for {user_email}")
    return result

@app.patch("/update_status")
def update_status(request: UpdateStatusRequest):
    logger.info(f"Updating status for {request.user_email} - {request.topic} at {request.start_time}")
    result = schedules_collection.update_one(
        {"user_email": request.user_email, "schedule": {"$elemMatch": {"start_time": request.start_time, "topic": request.topic}}},
        {"$set": {"schedule.$.status": request.status}}
    )
    if result.modified_count == 0:
        logger.error(f"Schedule item not found for {request.user_email}")
        raise HTTPException(status_code=404, detail="Schedule item not found")
    logger.info(f"Status updated for {request.user_email}")
    return {"message": "Status updated successfully"}