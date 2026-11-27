from datetime import datetime, time as dtime, timedelta
import pytz
from odoo import models, fields, api
from odoo.exceptions import UserError


def _fmt(hours):
    h, m = divmod(int(round(hours * 60)), 60)
    return '%02d:%02d' % (h, m)


class SavSlot(models.Model):
    _name = 'sav.slot'
    _description = 'Appointment Slot'
    _order = 'slot_date, hour_start'

    name = fields.Char(string='Slot', compute='_compute_name', store=True)
    display_time = fields.Char(string='Time', compute='_compute_name')
    slot_date = fields.Date(string='Date', required=True, index=True)
    hour_start = fields.Float(string='Start Hour', required=True)
    hour_end = fields.Float(string='End Hour', required=True)
    state = fields.Selection(
        [('available', 'Available'), ('booked', 'Booked'), ('disabled', 'Disabled')],
        string='Status', default='available', required=True, index=True)
    note = fields.Char(string='Reason')
    ticket_ids = fields.One2many('sav.ticket', 'slot_id', string='Tickets')
    start_datetime = fields.Datetime(string='Start', compute='_compute_datetimes', store=True)
    stop_datetime = fields.Datetime(string='End', compute='_compute_datetimes', store=True)

    _sql_constraints = [
        ('slot_unique', 'unique(slot_date, hour_start)', 'This time slot already exists.'),
    ]

    @api.depends('slot_date', 'hour_start', 'hour_end')
    def _compute_name(self):
        for slot in self:
            slot.display_time = '%s - %s' % (_fmt(slot.hour_start), _fmt(slot.hour_end))
            slot.name = '%s %s' % (slot.slot_date or '', slot.display_time)

    @api.depends('slot_date', 'hour_start', 'hour_end')
    def _compute_datetimes(self):
        """Local workshop time converted to UTC, for the calendar view."""
        tzname = self.env.company.partner_id.tz or self.env.user.tz or 'Africa/Tunis'
        tz = pytz.timezone(tzname)
        for slot in self:
            if not slot.slot_date:
                slot.start_datetime = slot.stop_datetime = False
                continue
            base = datetime.combine(slot.slot_date, dtime.min)
            slot.start_datetime = tz.localize(base + timedelta(hours=slot.hour_start)).astimezone(pytz.utc).replace(tzinfo=None)
            slot.stop_datetime = tz.localize(base + timedelta(hours=slot.hour_end)).astimezone(pytz.utc).replace(tzinfo=None)

    def _book(self):
        """Book the slot, locking its row so that two customers cannot take it at once."""
        self.ensure_one()
        self.env.cr.execute("SELECT state FROM sav_slot WHERE id = %s FOR UPDATE", (self.id,))
        row = self.env.cr.fetchone()
        if not row or row[0] != 'available':
            raise UserError("This time slot is no longer available. Please choose another one.")
        self.write({'state': 'booked'})

    def _release(self):
        for slot in self:
            active = slot.ticket_ids.filtered(lambda t: t.etat != 'annule')
            if slot.state == 'booked' and not active:
                slot.state = 'available'

    def action_disable(self):
        # Only free slots can be disabled (lunch break, holiday, shop closed...).
        for slot in self.filtered(lambda s: s.state == 'available'):
            slot.state = 'disabled'

    def action_enable(self):
        for slot in self.filtered(lambda s: s.state == 'disabled'):
            slot.state = 'available'


class SavSlotGenerator(models.TransientModel):
    _name = 'sav.slot.generator'
    _description = 'Generate Appointment Slots'

    date_from = fields.Date(string='From', required=True, default=fields.Date.today)
    date_to = fields.Date(string='To', required=True,
                          default=lambda self: fields.Date.today() + timedelta(days=13))
    hour_start = fields.Float(string='Opening Hour', default=9.0)
    hour_end = fields.Float(string='Closing Hour', default=17.0)
    duration = fields.Float(string='Slot Duration (hours)', default=1.0)
    lunch_start = fields.Float(string='Lunch Break Start', default=12.0)
    lunch_end = fields.Float(string='Lunch Break End', default=13.0)
    skip_weekends = fields.Boolean(string='Skip Saturdays and Sundays', default=True)

    def action_generate(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError("The end date must not be before the start date.")
        if self.duration <= 0 or self.hour_end <= self.hour_start:
            raise UserError("Check the opening hours and the slot duration.")
        Slot = self.env['sav.slot']
        existing = {(s.slot_date, s.hour_start) for s in Slot.search([
            ('slot_date', '>=', self.date_from), ('slot_date', '<=', self.date_to)])}
        vals = []
        day = self.date_from
        while day <= self.date_to:
            if not (self.skip_weekends and day.weekday() >= 5):
                hour = self.hour_start
                while hour + self.duration <= self.hour_end + 1e-6:
                    if (day, hour) not in existing:
                        lunch = (self.lunch_end > self.lunch_start
                                 and self.lunch_start <= hour < self.lunch_end)
                        vals.append({
                            'slot_date': day, 'hour_start': hour,
                            'hour_end': hour + self.duration,
                            'state': 'disabled' if lunch else 'available',
                            'note': 'Lunch break' if lunch else False,
                        })
                    hour += self.duration
            day += timedelta(days=1)
        Slot.create(vals)
        return {
            'type': 'ir.actions.act_window',
            'name': 'Appointments',
            'res_model': 'sav.slot',
            'view_mode': 'list',
        }
