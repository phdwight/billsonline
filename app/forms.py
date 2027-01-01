from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import IntegerField, DecimalField, SubmitField, SelectField
from wtforms.validators import NumberRange, InputRequired, StopValidation, ValidationError
from .repositories import MonthlyBillRepository


# Upper bound mainly rejects 'Infinity', which DecimalField would accept.
MAX_AMOUNT = 10**12


def _finite(_form, field):
    """Reject NaN/sNaN/Infinity, which Decimal parses happily."""
    if field.data is not None and not field.data.is_finite():
        # StopValidation: NumberRange would crash converting sNaN to float.
        raise StopValidation("Enter a number.")


class MonthForm(FlaskForm):
    year = IntegerField("Year", validators=[InputRequired(), NumberRange(min=2000, max=3000)])
    month = SelectField(
        "Month",
        choices=[
            (1, "January"), (2, "February"), (3, "March"), (4, "April"),
            (5, "May"), (6, "June"), (7, "July"), (8, "August"),
            (9, "September"), (10, "October"), (11, "November"), (12, "December"),
        ],
        coerce=int,
        validators=[InputRequired()],
    )

    def validate_month(self, field):
        if not getattr(self, 'check_duplicates', False):
            return
        year = self.year.data
        month = self.month.data
        if year is None or month is None:
            return
        repo = MonthlyBillRepository()
        if repo.find_by_year_month(int(year), int(month)):
            raise ValidationError(f"A month for {year}-{int(month):02d} already exists.")
    electricity_amount = DecimalField("Electricity", validators=[InputRequired(), _finite, NumberRange(min=0, max=MAX_AMOUNT)])
    water_amount = DecimalField("Water", validators=[InputRequired(), _finite, NumberRange(min=0, max=MAX_AMOUNT)])
    internet_amount = DecimalField("Internet", validators=[InputRequired(), _finite, NumberRange(min=0, max=MAX_AMOUNT)])
    submit = SubmitField("Save")
