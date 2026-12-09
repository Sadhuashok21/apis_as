from django.db import models



class Yashu(models.Model):

    name=models.CharField(max_length=30)

    nick_name=models.CharField(max_length=20)

    roll_no=models.CharField(max_length=30,unique=True,null=False,blank=False)

    class Meta:

        db_table='Yashu'

        managed=True



        

from django.conf import settings





class Assessment(models.Model):

    title = models.CharField(max_length=255)

    description = models.TextField(blank=True)



    created_at = models.DateTimeField(auto_now_add=True)



    def __str__(self):

        return self.title





class Question(models.Model):

    assessmentegg = models.ForeignKey(

        Assessment,

        on_delete=models.CASCADE,

        related_name="questions"

    )



    title = models.CharField(max_length=255)

    description = models.TextField()



    input_format = models.TextField(blank=True)

    output_format = models.TextField(blank=True)

    constraints = models.TextField(blank=True)



    difficulty = models.CharField(

        max_length=20,

        choices=[

            ("easy", "Easy"),

            ("medium", "Medium"),

            ("hard", "Hard"),

        ],

        default="easy"

    )



    points = models.PositiveIntegerField(default=100)



    created_at = models.DateTimeField(auto_now_add=True)



    def __str__(self):

        return self.title





class TestCase(models.Model):

    question = models.ForeignKey(

        Question,

        on_delete=models.CASCADE,

        related_name="test_cases"

    )



    input_data = models.TextField()

    expected_output = models.TextField()



    is_hidden = models.BooleanField(default=False)



    points = models.PositiveIntegerField(default=10)



    def __str__(self):

        return f"Test case for {self.question.title}"





class CodeSubmission(models.Model):

    STATUS_CHOICES = [

        ("pending", "Pending"),

        ("running", "Running"),

        ("accepted", "Accepted"),

        ("wrong_answer", "Wrong Answer"),

        ("error", "Error"),

        ("time_limit", "Time Limit Exceeded"),

    ]



    LANGUAGE_CHOICES = [

        ("python", "Python"),

        ("java", "Java"),

        ("cpp", "C++"),

        ("c", "C"),

        ("javascript", "JavaScript"),

    ]



    user = models.ForeignKey(

        settings.AUTH_USER_MODEL,

        on_delete=models.CASCADE,

        related_name="code_submissions"

    )



    question = models.ForeignKey(

        Question,

        on_delete=models.CASCADE,

        related_name="submissions"

    )



    source_code = models.TextField()



    language = models.CharField(

        max_length=20,

        choices=LANGUAGE_CHOICES

    )



    status = models.CharField(

        max_length=20,

        choices=STATUS_CHOICES,

        default="pending"

    )



    score = models.PositiveIntegerField(default=0)



    passed_test_cases = models.PositiveIntegerField(default=0)

    total_test_cases = models.PositiveIntegerField(default=0)



    execution_time = models.FloatField(

        null=True,

        blank=True

    )



    submitted_at = models.DateTimeField(auto_now_add=True)



    def __str__(self):

        return f"{self.user} - {self.question.title}"





class SubmissionResult(models.Model):

    submission = models.ForeignKey(

        CodeSubmission,

        on_delete=models.CASCADE,

        related_name="results"

    )



    test_case = models.ForeignKey(

        TestCase,

        on_delete=models.SET_NULL,

        null=True,

        blank=True

    )



    passed = models.BooleanField(default=False)



    actual_output = models.TextField(blank=True)

    error_message = models.TextField(blank=True)



    execution_time = models.FloatField(

        null=True,

        blank=True

    )



    def __str__(self):

        return f"Result for submission {self.submission_id}"