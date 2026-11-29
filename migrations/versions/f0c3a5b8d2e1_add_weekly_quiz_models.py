"""Add weekly quiz models

Revision ID: f0c3a5b8d2e1
Revises: d7f0f1a2b3c4
Create Date: 2026-04-01

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f0c3a5b8d2e1'
down_revision = 'd7f0f1a2b3c4'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'weekly_quiz',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('course_id', sa.Integer(), nullable=False),
        sa.Column('instructor_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=160), nullable=False),
        sa.Column('week_of', sa.Date(), nullable=False),
        sa.Column('instructions', sa.Text(), nullable=True),
        sa.Column('is_published', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['course_id'], ['course.id'], ),
        sa.ForeignKeyConstraint(['instructor_id'], ['instructor.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('course_id', 'week_of', name='uq_weekly_quiz_course_week')
    )

    op.create_index('ix_weekly_quiz_course_published_week', 'weekly_quiz', ['course_id', 'is_published', 'week_of'])

    op.create_table(
        'weekly_quiz_question',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('quiz_id', sa.Integer(), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False),
        sa.Column('points', sa.Integer(), nullable=True),
        sa.Column('order', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['quiz_id'], ['weekly_quiz.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    op.create_index('ix_weekly_quiz_question_quiz_order', 'weekly_quiz_question', ['quiz_id', 'order'])

    op.create_table(
        'weekly_quiz_option',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('question_id', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('is_correct', sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(['question_id'], ['weekly_quiz_question.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    op.create_index('ix_weekly_quiz_option_question', 'weekly_quiz_option', ['question_id'])

    op.create_table(
        'weekly_quiz_attempt',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('quiz_id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('submitted_at', sa.DateTime(), nullable=True),
        sa.Column('score', sa.Integer(), nullable=True),
        sa.Column('total_points', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['quiz_id'], ['weekly_quiz.id'], ),
        sa.ForeignKeyConstraint(['student_id'], ['user.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    op.create_index('ix_weekly_quiz_attempt_quiz_student_submitted', 'weekly_quiz_attempt', ['quiz_id', 'student_id', 'submitted_at'])

    op.create_table(
        'weekly_quiz_answer',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('attempt_id', sa.Integer(), nullable=False),
        sa.Column('question_id', sa.Integer(), nullable=False),
        sa.Column('option_id', sa.Integer(), nullable=False),
        sa.Column('answered_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['attempt_id'], ['weekly_quiz_attempt.id'], ),
        sa.ForeignKeyConstraint(['option_id'], ['weekly_quiz_option.id'], ),
        sa.ForeignKeyConstraint(['question_id'], ['weekly_quiz_question.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    op.create_index('ix_weekly_quiz_answer_attempt', 'weekly_quiz_answer', ['attempt_id'])


def downgrade():
    op.drop_index('ix_weekly_quiz_answer_attempt', table_name='weekly_quiz_answer')
    op.drop_table('weekly_quiz_answer')

    op.drop_index('ix_weekly_quiz_attempt_quiz_student_submitted', table_name='weekly_quiz_attempt')
    op.drop_table('weekly_quiz_attempt')

    op.drop_index('ix_weekly_quiz_option_question', table_name='weekly_quiz_option')
    op.drop_table('weekly_quiz_option')

    op.drop_index('ix_weekly_quiz_question_quiz_order', table_name='weekly_quiz_question')
    op.drop_table('weekly_quiz_question')

    op.drop_index('ix_weekly_quiz_course_published_week', table_name='weekly_quiz')
    op.drop_table('weekly_quiz')

