import sqlite3

def clear_database():
    try:
        conn = sqlite3.connect('incidents.db')
        cursor = conn.cursor()
        
        # This keeps the table structure but deletes all entries
        cursor.execute("DELETE FROM incidents")
        
        # Optional: Reset the ID counter back to 1
        cursor.execute("DELETE FROM sqlite_sequence WHERE name='incidents'")
        
        conn.commit()
        conn.close()
        print("🗑️ Database cleared! Your next ticket will be #1.")
    except Exception as e:
        print(f"❌ Error clearing DB: {e}")

if __name__ == "__main__":
    clear_database()