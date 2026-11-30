from django.db import models


class State(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=5, unique=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class District(models.Model):
    state = models.ForeignKey(State, on_delete=models.CASCADE, related_name='districts')
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        unique_together = [('state', 'name')]

    def __str__(self):
        return f"{self.name}, {self.state.name}"


class Mandal(models.Model):
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='mandals')
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        unique_together = [('district', 'name')]

    def __str__(self):
        return f"{self.name}, {self.district.name}"


class Village(models.Model):
    mandal = models.ForeignKey(Mandal, on_delete=models.CASCADE, related_name='villages')
    name = models.CharField(max_length=100)
    pincode = models.CharField(max_length=10, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        unique_together = [('mandal', 'name')]

    def __str__(self):
        return f"{self.name}, {self.mandal.name}"
