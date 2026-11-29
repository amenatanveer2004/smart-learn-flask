from models import db, Course, Instructor, User
import re
from sqlalchemy.exc import OperationalError, ProgrammingError

class Chatbot:
    def __init__(self):
        self.greetings = ["hello", "hi", "hey", "good morning", "good afternoon", "good evening"]
        self.farewells = ["bye", "goodbye", "see you", "thanks", "thank you"]
        self.help_keywords = ["help", "what can you do", "commands", "options"]

    def get_response(self, user_input):
        try:
            user_input = (user_input or "").lower().strip()

            # Check for greetings
            if any(greet in user_input for greet in self.greetings):
                return "Hello! I'm here to help you with information about our courses. What would you like to know?"

            # Check for farewells
            if any(farewell in user_input for farewell in self.farewells):
                return "Goodbye! Feel free to ask me about courses anytime."

            # Check for help
            if any(help_word in user_input for help_word in self.help_keywords):
                return "I can help you with information about our courses. You can ask me about:\n- Available courses\n- Course descriptions\n- Instructors\n- Specific course details\nJust type your question!"

            # Check for course-related queries
            if "course" in user_input or "courses" in user_input:
                return self.handle_course_query(user_input)

            # Check for instructor queries
            if "instructor" in user_input or "teacher" in user_input or "professor" in user_input:
                return self.handle_instructor_query(user_input)

            # Default response
            return "I'm sorry, I didn't understand that. Try asking about our courses or instructors!"
        except (OperationalError, ProgrammingError):
            return "I’m having trouble loading course data right now. Please try again."
        except Exception:
            return "Something went wrong. Please try again."

    def handle_course_query(self, user_input):
        try:
            courses = Course.query.all()
        except (OperationalError, ProgrammingError):
            return "I can’t load courses right now. Please try again."

        # List all courses
        if "list" in user_input or "all" in user_input or "available" in user_input:
            if courses:
                course_list = "\n".join([f"- {course.title}" for course in courses])
                return f"Here are our available courses:\n{course_list}"
            else:
                return "Sorry, no courses are currently available."

        # Search for specific course
        for course in courses:
            if course.title.lower() in user_input:
                instructor = Instructor.query.get(course.instructor_id)
                instructor_name = instructor.user.fullname if instructor and instructor.user else "Unknown"
                return f"Course: {course.title}\nDescription: {course.description or 'No description available'}\nInstructor: {instructor_name}"

        # Ask about course details
        if "description" in user_input or "about" in user_input or "details" in user_input:
            return "Please specify which course you'd like to know about. For example: 'Tell me about Python Programming'"

        return "I can tell you about our courses. Try asking 'list all courses' or 'tell me about [course name]'"

    def handle_instructor_query(self, user_input):
        try:
            instructors = Instructor.query.all()
        except (OperationalError, ProgrammingError):
            return "I can’t load instructors right now. Please try again."

        # List all instructors
        if "list" in user_input or "all" in user_input:
            if instructors:
                instructor_list = "\n".join([f"- {inst.user.fullname} ({inst.department or 'No department'})" for inst in instructors if inst.user])
                return f"Here are our instructors:\n{instructor_list}"
            else:
                return "Sorry, no instructors are currently listed."

        # Search for specific instructor
        for inst in instructors:
            if inst.user and inst.user.fullname.lower() in user_input:
                courses = Course.query.filter_by(instructor_id=inst.id).all()
                course_titles = [c.title for c in courses] if courses else ["No courses assigned"]
                return f"Instructor: {inst.user.fullname}\nDepartment: {inst.department or 'Not specified'}\nCourses: {', '.join(course_titles)}"

        return "I can tell you about our instructors. Try asking 'list all instructors' or 'tell me about [instructor name]'"

# Global chatbot instance
chatbot = Chatbot()
