from datetime import timedelta
from odoo import http, fields
from odoo.exceptions import UserError
from odoo.http import request


class SavWebsite(http.Controller):
    """Online appointment, repair tracking and quote answer (e-commerce side of the module)."""

    # ----- helpers -----
    def _slot_groups(self):
        today = fields.Date.today()
        slots = request.env['sav.slot'].sudo().search([
            ('state', '=', 'available'),
            ('slot_date', '>', today),
            ('slot_date', '<=', today + timedelta(days=30)),
        ], order='slot_date, hour_start')
        groups = {}
        for slot in slots:
            groups.setdefault(slot.slot_date, []).append(slot)
        return [{'label': day.strftime('%A %d %B %Y'), 'slots': items}
                for day, items in sorted(groups.items())]

    def _page_values(self, post=None, error=None):
        user = request.env.user
        values = {}
        if post:
            values = dict(post)
        elif not user._is_public():
            partner = user.partner_id
            values = {'name': partner.name or '', 'email': partner.email or '',
                      'phone': partner.phone or ''}
        return {
            'device_types': request.env['sav.appareil']._fields['type_appareil'].selection,
            'slot_groups': self._slot_groups(),
            'values': values,
            'error': error,
        }

    def _get_ticket(self, token):
        if not token:
            return request.env['sav.ticket']
        return request.env['sav.ticket'].sudo().search([('access_token', '=', token)], limit=1)

    # ----- appointment form -----
    @http.route('/repair-request', type='http', auth='public', website=True)
    def repair_request_form(self, **kw):
        return request.render('sav_workshop.repair_request_page', self._page_values())

    @http.route('/repair-request/submit', type='http', auth='public',
                methods=['POST'], website=True)
    def repair_request_submit(self, **post):
        env = request.env
        required = ('name', 'email', 'device_name', 'issue', 'address', 'slot_id')
        if not all((post.get(key) or '').strip() for key in required):
            return request.render('sav_workshop.repair_request_page', self._page_values(
                post, "Please fill in all the required fields, including an appointment time."))
        try:
            slot = env['sav.slot'].sudo().browse(int(post['slot_id'])).exists()
        except ValueError:
            slot = env['sav.slot']
        if not slot or slot.state != 'available':
            return request.render('sav_workshop.repair_request_page', self._page_values(
                post, "This time slot is no longer available. Please choose another one."))

        email = post['email'].strip()
        try:
            with env.cr.savepoint():
                partner = env['res.partner'].sudo().search([('email', '=ilike', email)], limit=1)
                if not partner:
                    partner = env['res.partner'].sudo().create({
                        'name': post['name'].strip(), 'email': email,
                        'phone': (post.get('phone') or '').strip(),
                    })
                valid_types = [k for k, _l in env['sav.appareil']._fields['type_appareil'].selection]
                device_type = post.get('device_type') if post.get('device_type') in valid_types else 'autre'
                device = env['sav.appareil'].sudo().create({
                    'name': post['device_name'].strip(),
                    'marque': (post.get('brand') or '').strip(),
                    'numero_serie': (post.get('serial') or '').strip(),
                    'type_appareil': device_type,
                    'client_id': partner.id,
                })
                ticket = env['sav.ticket'].sudo().create({
                    'client_id': partner.id,
                    'appareil_id': device.id,
                    'panne': post['issue'].strip(),
                    'etat': 'rdv',
                    'slot_id': slot.id,
                    'pickup_address': post['address'].strip(),
                })
        except UserError as error:
            return request.render('sav_workshop.repair_request_page',
                                  self._page_values(post, error.args[0]))
        return request.render('sav_workshop.repair_request_thanks',
                              {'ticket': ticket, 'slot': slot})

    # ----- tracking -----
    @http.route('/repair-status', type='http', auth='public', website=True)
    def repair_status_form(self, **kw):
        return request.render('sav_workshop.repair_status_page', {'error': None, 'values': {}})

    @http.route('/repair-status/lookup', type='http', auth='public',
                methods=['POST'], website=True)
    def repair_status_lookup(self, **post):
        reference = (post.get('reference') or '').strip()
        email = (post.get('email') or '').strip().lower()
        ticket = request.env['sav.ticket'].sudo().search([('name', '=ilike', reference)], limit=1)
        partner_email = (ticket.client_id.email or '').strip().lower()
        if not ticket or not partner_email or partner_email != email:
            return request.render('sav_workshop.repair_status_page', {
                'error': "No repair found with this reference and email.", 'values': post})
        ticket._ensure_token()
        return request.redirect('/repair/track/%s' % ticket.access_token)

    @http.route('/repair/track/<string:token>', type='http', auth='public', website=True)
    def repair_track(self, token, **kw):
        ticket = self._get_ticket(token)
        if not ticket:
            return request.not_found()
        invoice = ticket.facture_id
        invoice_url = False
        if invoice and invoice.state == 'posted' and invoice.payment_state not in ('paid', 'in_payment'):
            invoice_url = invoice.get_portal_url()
        return request.render('sav_workshop.repair_tracking_page', {
            'invoice_url': invoice_url,
            'ticket': ticket,
            'steps': ticket._tracking_steps(),
            'status_message': ticket._tracking_message(),
        })

    @http.route('/repair/track/<string:token>/decision', type='http', auth='public',
                methods=['POST'], website=True)
    def repair_decision(self, token, **post):
        ticket = self._get_ticket(token)
        if not ticket:
            return request.not_found()
        if ticket.etat == 'devis':
            if post.get('decision') == 'accept':
                ticket.action_quote_accept(online=True)
            elif post.get('decision') == 'reject':
                ticket.action_quote_reject(online=True)
        return request.redirect('/repair/track/%s' % token)
