# 🚚 Fleet Weather Alert System

A real-time fleet safety system that monitors weather risks and automatically generates alerts for trucks, operators, and fleet managers.

This system helps logistics companies reduce accidents, delays, and operational risks caused by severe weather.

---

## 🚀 Key Features

✔ Fleet & operator management  
✔ Real-time truck location tracking  
✔ Weather event monitoring  
✔ Automatic risk alert generation  
✔ Background processing using Celery & Redis  
✔ Alert severity & safety recommendations  
✔ Notification logging & delivery tracking  
✔ REST API for dashboard & integrations  

---

## 🛠 Tech Stack

- **Backend:** Django, Django REST Framework  
- **Async Processing:** Celery  
- **Message Broker:** Redis  
- **Database:** SQLite (local) / PostgreSQL (production ready)  
- **Task Scheduler:** Celery Beat  
- **Container Ready:** Docker support  

---

## 📡 API Endpoints

| Endpoint | Description |
|----------|------------|
| `/api/trucks/` | List fleet trucks |
| `/api/alerts/` | View generated alerts |
| `/api/dashboard/` | Fleet dashboard stats |
| `/api/rules/` | Alert rule management |
| `/api/weather/check/` | Trigger weather check |
| `/api/trucks/<id>/location/` | Update truck location |

---

## ⚙️ System Workflow

Fleet Location → Weather Engine → Risk Analysis → Alert Generation → Notifications

---

## ⚙️ Setup Instructions

### 1️⃣ Clone the repository

```bash
git clone https://github.com/Unique-utkarsh/truck_alert.git
cd truck_alert
