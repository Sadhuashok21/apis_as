from django.test import TestCase

from django.contrib.auth import get_user_model



from .models import (

    Assessment,

    Question,

    TestCase as AssessmentTestCase,

    CodeSubmission,

    SubmissionResult,

)



User = get_user_model()





class AssessmentModelTests(TestCase):



    def setUp(self):

        self.student = User.objects.create_user(

            username="student1",

            email="student1@example.com",

            password="testpassword123"

        )



        self.assessment = Assessment.objects.create(

            title="Python Assessment",

            description="Basic Python programming questions"

        )



        self.question = Question.objects.create(

            assessment=self.assessment,

            title="Print a Number",

            description="Read an integer and print it.",

            points=100

        )



        self.test_case = AssessmentTestCase.objects.create(

            question=self.question,

            input_data="5",

            expected_output="5",

            points=100

        )



    def test_assessment_creation(self):

        self.assertEqual(

            self.assessment.title,

            "Python Assessment"

        )



    def test_question_belongs_to_assessment(self):

        self.assertEqual(

            self.question.assessment,

            self.assessment

        )



    def test_test_case_belongs_to_question(self):

        self.assertEqual(

            self.test_case.question,

            self.question

        )



    def test_code_submission_storage(self):

        submission = CodeSubmission.objects.create(

            user=self.student,

            question=self.question,

            source_code="print(input())",

            language="python"

        )



        self.assertEqual(

            submission.user,

            self.student

        )



        self.assertEqual(

            submission.source_code,

            "print(input())"

        )



    def test_submission_result_storage(self):

        submission = CodeSubmission.objects.create(

            user=self.student,

            question=self.question,

            source_code="print(input())",

            language="python"

        )



        result = SubmissionResult.objects.create(

            submission=submission,

            test_case=self.test_case,

            passed=True,

            actual_output="5"

        )



        self.assertTrue(result.passed)



        self.assertEqual(

            result.submission,

            submission

        )



    def test_student_can_have_multiple_submissions(self):

        CodeSubmission.objects.create(

            user=self.student,

            question=self.question,

            source_code="print(5)",

            language="python"

        )



        CodeSubmission.objects.create(

            user=self.student,

            question=self.question,

            source_code="print(input())",

            language="python"

        )



        self.assertEqual(

            CodeSubmission.objects.filter(

                user=self.student,

                question=self.question

            ).count(),

            2

        )