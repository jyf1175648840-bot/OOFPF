
import sqlite3
import json
import os
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
from contextlib import contextmanager
import click


DB_PATH = os.getenv("HABIT_TRACKER_DB", "habits.db")

# ==================== Habit class ====================
@dataclass
class Habit:
    DAILY = "daily"
    WEEKLY = "weekly"
    
    id: Optional[int] = None
    name: str = ""
    description: str = ""
    periodicity: str = DAILY
    creation_date: datetime = field(default_factory=datetime.now)
    current_streak: int = 0
    longest_streak: int = 0
    completions: List[datetime] = field(default_factory=list)
    last_completion: Optional[datetime] = None
    
    def __post_init__(self):
        if self.periodicity not in [self.DAILY, self.WEEKLY]:
            raise ValueError(f"period has to be '{self.DAILY}' or '{self.WEEKLY}'")
    
    def mark_complete(self, completion_time: Optional[datetime] = None) -> bool:
        completion_time = completion_time or datetime.now()
        
        # check if habit is complete
        for comp in self.completions:
            if self._same_period(comp, completion_time):
                return False
        
        self.completions.append(completion_time)
        self.last_completion = completion_time
        self.current_streak = self.calculate_streak()
        
        if self.current_streak > self.longest_streak:
            self.longest_streak = self.current_streak
        
        return True
    
    def calculate_streak(self) -> int:
        if not self.completions:
            return 0
        
        completions = sorted(self.completions)
        streak = 1
        
        for i in range(len(completions)-1, 0, -1):
            if self._are_consecutive(completions[i], completions[i-1]):
                streak += 1
            else:
                break
        
        return streak
    
    def check_if_broken(self) -> bool:
        if not self.completions:
            next_deadline = self._get_next_period_end(self.creation_date)
            return datetime.now() > next_deadline
        
        last_completion = self.completions[-1]
        period_end = self._get_next_period_end(last_completion)
        return datetime.now() > period_end
    
    def _same_period(self, time1: datetime, time2: datetime) -> bool:
        if self.periodicity == self.DAILY:
            return time1.date() == time2.date()
        else:
            return time1.isocalendar()[:2] == time2.isocalendar()[:2]
    
    def _are_consecutive(self, later: datetime, earlier: datetime) -> bool:
        if self.periodicity == self.DAILY:
            return (later.date() - earlier.date()).days == 1
        else:
            # check if it's contiunes week
            year1, week1 = earlier.isocalendar()[:2]
            year2, week2 = later.isocalendar()[:2]
            week_diff = (year2 - year1) * 52 + (week2 - week1)
            return week_diff == 1
    
    def _get_next_period_end(self, start_time: datetime) -> datetime:
        if self.periodicity == self.DAILY:
            next_day = start_time.date() + timedelta(days=1)
            return datetime.combine(next_day, datetime.min.time())
        else:
            days_until_sunday = 6 - start_time.weekday()
            next_sunday = start_time + timedelta(days=days_until_sunday)
            return datetime.combine(next_sunday.date(), datetime.max.time())

# ==================== data storage ====================
class SQLiteStorage:
    def __init__(self, db_path=None):
        self.db_path = db_path or DB_PATH
        self._init_db()
    
    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS habits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                description TEXT,
                periodicity TEXT NOT NULL,
                creation_date TEXT NOT NULL,
                current_streak INTEGER DEFAULT 0,
                longest_streak INTEGER DEFAULT 0
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS completions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                habit_id INTEGER NOT NULL,
                completion_time TEXT NOT NULL,
                FOREIGN KEY (habit_id) REFERENCES habits(id)
            )
        ''')
        conn.commit()
        conn.close()
    
    def save_habit(self, habit: Habit) -> int:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        if habit.id is None:
            cursor.execute('''
                INSERT INTO habits (name, description, periodicity, creation_date,
                                  current_streak, longest_streak)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (habit.name, habit.description, habit.periodicity,
                  habit.creation_date.isoformat(), habit.current_streak,
                  habit.longest_streak))
            habit_id = cursor.lastrowid
        else:
            cursor.execute('''
                UPDATE habits 
                SET name=?, description=?, periodicity=?, creation_date=?,
                    current_streak=?, longest_streak=?
                WHERE id=?
            ''', (habit.name, habit.description, habit.periodicity,
                  habit.creation_date.isoformat(), habit.current_streak,
                  habit.longest_streak, habit.id))
            habit_id = habit.id
        
        # save the data
        cursor.execute('DELETE FROM completions WHERE habit_id = ?', (habit_id,))
        for completion in habit.completions:
            cursor.execute('''
                INSERT INTO completions (habit_id, completion_time)
                VALUES (?, ?)
            ''', (habit_id, completion.isoformat()))
        
        conn.commit()
        conn.close()
        return habit_id
    
    def load_habits(self) -> List[Habit]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM habits')
        habits = []
        
        for row in cursor.fetchall():
            habit = Habit(
                id=row[0],
                name=row[1],
                description=row[2],
                periodicity=row[3],
                creation_date=datetime.fromisoformat(row[4]),
                current_streak=row[5],
                longest_streak=row[6]
            )
            
            # output the complete record
            cursor.execute(
                'SELECT completion_time FROM completions WHERE habit_id = ? ORDER BY completion_time',
                (habit.id,)
            )
            completions = cursor.fetchall()
            habit.completions = [datetime.fromisoformat(c[0]) for c in completions]
            
            if habit.completions:
                habit.last_completion = habit.completions[-1]
            
            habits.append(habit)
        
        conn.close()
        return habits

# ==================== CLI ====================
@click.group()
def cli():
    pass

@cli.command()
@click.option('--name', required=True, help='Habit_name')
@click.option('--description', default='', help='Habit_description')
@click.option('--periodicity', type=click.Choice(['daily', 'weekly']),
              required=True, help='Habit_period')
def create(name, description, periodicity):
    """create new habits"""
    storage = SQLiteStorage()
    habits = storage.load_habits()
    
    # check exist
    for habit in habits:
        if habit.name == name:
            print(f"Error：Habit '{name}' exist")
            return
    
    habit = Habit(
        name=name,
        description=description,
        periodicity=periodicity
    )
    
    habit_id = storage.save_habit(habit)
    print(f"Habit '{name}' sucessfully_create！ID: {habit_id}")

@cli.command()
@click.option('--name', help='Habit_name')
def complete(name):
    """mark complete habit"""
    storage = SQLiteStorage()
    habits = storage.load_habits()
    
    habit = None
    for h in habits:
        if h.name == name:
            habit = h
            break
    
    if not habit:
        print(f"Error：habit '{name}' not exist")
        return
    
    if habit.mark_complete():
        storage.save_habit(habit)
        print(f"Habit '{name}' Complete！")
        print(f"Current longest streak: {habit.current_streak}")
        print(f"History longest streak: {habit.longest_streak}")
    else:
        print(f"Habit '{name}' complete in period")

@cli.command()
def list_habits():
    """List all habits"""
    storage = SQLiteStorage()
    habits = storage.load_habits()
    
    if not habits:
        print("No habit yet")
        return
    
    print("\n" + "="*60)
    print("Your habit：")
    print("="*60)
    
    for habit in habits:
        status = "✅" if not habit.check_if_broken() else "❌"
        period_display = "Daily" if habit.periodicity == Habit.DAILY else "Weekly"
        print(f"{status} {habit.name} ({period_display})")
        print(f"   description: {habit.description or 'None'}")
        print(f"   Current longest streak: {habit.current_streak}")
        print(f"   Histroy longest streak: {habit.longest_streak}")
        print(f"   total complete time: {len(habit.completions)}")
        if habit.completions:
            last = habit.completions[-1].strftime("%Y-%m-%d %H:%M")
            print(f"   last time complete: {last}")
        print()

@cli.command()
def stats():
    """Habit stats"""
    storage = SQLiteStorage()
    habits = storage.load_habits()
    
    total_habits = len(habits)
    daily_habits = len([h for h in habits if h.periodicity == Habit.DAILY])
    weekly_habits = len([h for h in habits if h.periodicity == Habit.WEEKLY])
    broken_habits = len([h for h in habits if h.check_if_broken()])
    
    print("\n📊 Habit Stats")
    print("="*40)
    print(f"total habits: {total_habits}")
    print(f"Daily habits: {daily_habits}")
    print(f"Weekly habits: {weekly_habits}")
    print(f"Broken habits: {broken_habits}")
    
    if habits:
        # count totaly complete times
        total_completions = sum(len(h.completions) for h in habits)
        print(f"total total_complete: {total_completions}")
        
        # find best streak
        if any(h.longest_streak > 0 for h in habits):
            best_streak = max(habits, key=lambda h: h.longest_streak)
            print(f"\n🏆 best_streak: {best_streak.name} ({best_streak.longest_streak}day)")
        # show streak record rankings
        print("\n📈 streak rank:")
        sorted_habits = sorted(habits, key=lambda h: h.current_streak, reverse=True)
        for i, habit in enumerate(sorted_habits[:5], 1):
            if habit.current_streak > 0:
                print(f"  {i}. {habit.name}: {habit.current_streak}day")

@cli.command()
@click.option('--name', required=True, help='name of delete habit')
def delete(name):
    """delete habit"""
    storage = SQLiteStorage()
    
    conn = sqlite3.connect(storage.db_path)
    cursor = conn.cursor()
    
    # find habit name
    cursor.execute('SELECT id FROM habits WHERE name = ?', (name,))
    result = cursor.fetchone()
    
    if not result:
        print(f"Error：habit '{name}' Not_exist")
        conn.close()
        return
    
    habit_id = result[0]
    
    # delete all information
    cursor.execute('DELETE FROM completions WHERE habit_id = ?', (habit_id,))
    # delete habit
    cursor.execute('DELETE FROM habits WHERE id = ?', (habit_id,))
    
    conn.commit()
    conn.close()
    print(f"habit '{name}' deleted")

@cli.command()
@click.option('--format', type=click.Choice(['json', 'csv']), default='json', help='Export format')
@click.option('--output', default='habits_export.json', help='Output filename')
def export(format, output):
    """Output habit data"""
    storage = SQLiteStorage()
    habits = storage.load_habits()
    
    if format == 'json':
        data = []
        for habit in habits:
            habit_dict = {
                'name': habit.name,
                'description': habit.description,
                'periodicity': habit.periodicity,
                'creation_date': habit.creation_date.isoformat(),
                'current_streak': habit.current_streak,
                'longest_streak': habit.longest_streak,
                'completions': [c.isoformat() for c in habit.completions]
            }
            data.append(habit_dict)
        
        with open(output, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"Data export to {output}")
    
    elif format == 'csv':
        import csv
        with open(output, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['name', 'description', 'periodicity', 'create date', 'current streak', 'longest streak', 'complete time'])
            for habit in habits:
                writer.writerow([
                    habit.name,
                    habit.description,
                    habit.periodicity,
                    habit.creation_date.strftime('%Y-%m-%d'),
                    habit.current_streak,
                    habit.longest_streak,
                    len(habit.completions)
                ])
        print(f"Data export to {output}")

@cli.command()
def reminders():
    """show the almost break habit"""
    storage = SQLiteStorage()
    habits = storage.load_habits()
    
    now = datetime.now()
    upcoming_habits = []
    
    for habit in habits:
        if habit.completions:
            last_completion = habit.completions[-1]
            deadline = habit._get_next_period_end(last_completion)
            time_left = deadline - now
            
            # only show upcoming habit in 7 days
            if 0 <= time_left.total_seconds() <= 7 * 24 * 3600:
                upcoming_habits.append((habit, deadline, time_left))
    
    if not upcoming_habits:
        print("🎉 Congratulations! No upcoming habits")
        return
    
    print("\n⏰ Upcoming Habits")
    print("="*50)
    
    # Sort by remaining time
    upcoming_habits.sort(key=lambda x: x[2])
    
    for habit, deadline, time_left in upcoming_habits:
        days_left = time_left.days
        hours_left = time_left.seconds // 3600
        
        if days_left > 0:
            time_str = f"{days_left} days left"
        elif hours_left > 0:
            time_str = f"{hours_left} hours left"
        else:
            time_str = "Due soon!"
        
        period_str = "Daily" if habit.periodicity == Habit.DAILY else "Weekly"
        deadline_str = deadline.strftime("%Y-%m-%d %H:%M")
        
        print(f"📌 {habit.name} ({period_str})")
        print(f"   Deadline: {deadline_str}")
        print(f"   {time_str}")
        print()

@cli.command()
def demo():
    """Create demo data"""
    storage = SQLiteStorage()
    
    demo_habits = [
        Habit(name="Morning meditation", description="Meditate for 10 minutes daily", periodicity="daily"),
        Habit(name="Evening journal", description="Write journal before sleep", periodicity="daily"),
        Habit(name="Weekly planning", description="Plan next week every Sunday", periodicity="weekly"),
        Habit(name="Exercise", description="Workout 3 times per week", periodicity="weekly"),
        Habit(name="Reading", description="Read for 30 minutes daily", periodicity="daily"),
    ]
    
    for habit in demo_habits:
         # Add some completion records
        for i in range(5):
            days_ago = (4 - i) * 2 if habit.periodicity == "weekly" else (4 - i)
            completion_time = datetime.now() - timedelta(days=days_ago)
            habit.mark_complete(completion_time)
        
        storage.save_habit(habit)
        print(f"Created demo habit: {habit.name}")
    
    print("\nDemo data created!")
    print("Use 'list-habits' command to view all habits")
    print("Use 'stats' command to view statistics")

@cli.command()
def init():
    """Initialize database"""
    storage = SQLiteStorage()
    print(f"Database initialized: {storage.db_path}")
    print("Use 'create' command to create your first habit")
    print("Or use 'demo' command to create demo data")
    
@cli.command()
def reset():
    """Reset the programe"""
    storage = SQLiteStorage()
    
    import os
    if os.path.exists(storage.db_path):
        os.remove(storage.db_path)

    storage._init_db()
    print("✅ all data reset")

if __name__ == "__main__":
    cli()


