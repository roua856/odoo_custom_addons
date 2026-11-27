import uuid
from markupsafe import Markup
from odoo import models, fields, api
from odoo.exceptions import AccessError, UserError


class SavTicket(models.Model):
    _name = 'sav.ticket'
    _description = 'Repair Ticket'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Reference', required=True, copy=False,
                       readonly=True, default='New')
    client_id = fields.Many2one('res.partner', string='Customer',
                                required=True, tracking=True)
    appareil_id = fields.Many2one('sav.appareil', string='Device', required=True,
                                  domain="[('client_id', '=', client_id)]")
    technicien_id = fields.Many2one(
        'hr.employee', string='Technician',
        domain="[('job_title', 'ilike', 'technician')]",
        tracking=True,
    )
    technician_open_count = fields.Integer(
        string='Technician Open Tickets', related='technicien_id.sav_open_count')
    technician_overloaded = fields.Boolean(
        string='Technician Overloaded', related='technicien_id.sav_overloaded')
    date_reception = fields.Datetime(string='Reception Date',
                                     default=fields.Datetime.now)
    date_prevue = fields.Date(string='Planned Date')
    panne = fields.Text(string='Reported Issue')
    diagnostic = fields.Text(string='Diagnosis')
    etat = fields.Selection(
        [
            ('rdv', 'Appointment'),
            ('recu', 'Received'),
            ('diagnostic', 'Diagnosis'),
            ('devis', 'Quote Sent'),
            ('en_reparation', 'In Repair'),
            ('pret', 'Ready'),
            ('livre', 'Delivered'),
            ('annule', 'Cancelled'),
        ],
        string='Status', default='recu', tracking=True,
    )
    piece_ids = fields.One2many('sav.piece', 'ticket_id', string='Parts')
    main_oeuvre = fields.Float(string='Labor Cost')
    total = fields.Float(string='Repair Total', compute='_compute_total', store=True)
    company_id = fields.Many2one('res.company', string='Company',
                                 default=lambda self: self.env.company)

    # Appointment, pickup and return
    slot_id = fields.Many2one('sav.slot', string='Appointment', copy=False,
                              domain="[('state', '=', 'available')]", tracking=True)
    appointment_start = fields.Datetime(string='Appointment Start', related='slot_id.start_datetime', store=True)
    appointment_stop = fields.Datetime(string='Appointment End', related='slot_id.stop_datetime', store=True)
    pickup_address = fields.Text(string='Pickup Address')
    collected_date = fields.Datetime(string='Collected On', copy=False, readonly=True)
    quote_sent_date = fields.Datetime(string='Quote Sent On', copy=False, readonly=True)
    returned_date = fields.Datetime(string='Returned On', copy=False, readonly=True)
    delivery_fee = fields.Float(string='Delivery Fees',
                                default=lambda self: self._default_delivery_fee())

    # Customer tracking on the website
    access_token = fields.Char(string='Access Token', copy=False,
                               default=lambda self: uuid.uuid4().hex)
    tracking_url = fields.Char(string='Tracking Link', compute='_compute_tracking_url')

    # Purchases
    fournisseur_id = fields.Many2one('res.partner', string='Vendor')
    purchase_ids = fields.One2many('purchase.order', 'sav_ticket_id', string='Purchase Orders')
    purchase_count = fields.Integer(string='Purchases', compute='_compute_purchase_count')

    # Invoicing
    facture_id = fields.Many2one('account.move', string='Invoice', copy=False, readonly=True)

    payment_state = fields.Selection(
        [('none', 'No invoice'), ('not_paid', 'Not paid'), ('partial', 'Partially paid'), ('paid', 'Paid')],
        string='Payment', compute='_compute_payment')
    amount_due = fields.Float(string='Amount Due', compute='_compute_payment')

    # Stock
    stock_picking_id = fields.Many2one('stock.picking', string='Stock Move',
                                       copy=False, readonly=True)

    # ----- Defaults and computes -----
    @api.model
    def _default_delivery_fee(self):
        return float(self.env['ir.config_parameter'].sudo()
                     .get_param('sav_workshop.delivery_fee', 15))

    @api.depends('piece_ids.sous_total', 'main_oeuvre')
    def _compute_total(self):
        for ticket in self:
            ticket.total = sum(ticket.piece_ids.mapped('sous_total')) + ticket.main_oeuvre

    @api.depends('facture_id.payment_state', 'facture_id.state', 'facture_id.amount_residual')
    def _compute_payment(self):
        for ticket in self:
            invoice = ticket.sudo().facture_id
            if not invoice or invoice.state != 'posted':
                ticket.payment_state, ticket.amount_due = 'none', 0.0
            else:
                state = invoice.payment_state
                ticket.payment_state = ('paid' if state in ('paid', 'in_payment')
                                        else 'partial' if state == 'partial' else 'not_paid')
                ticket.amount_due = invoice.amount_residual

    @api.depends('purchase_ids')
    def _compute_purchase_count(self):
        for ticket in self:
            ticket.purchase_count = len(ticket.purchase_ids)

    @api.depends('access_token')
    def _compute_tracking_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        for ticket in self:
            ticket.tracking_url = ('%s/repair/track/%s' % (base, ticket.access_token)
                                   if ticket.access_token else False)

    def _ensure_token(self):
        for ticket in self.sudo():
            if not ticket.access_token:
                ticket.access_token = uuid.uuid4().hex

    def _require_role(self, *roles):
        """Server-side check of the SAV roles (the buttons are also hidden in the views)."""
        if self.env.su or self.env.user.has_group('base.group_system'):
            return
        if not any(self.env.user.has_group('sav_workshop.group_sav_%s' % role) for role in roles):
            raise AccessError("You are not allowed to do this. Required role: %s."
                              % " or ".join(role.title() for role in roles))

    def _send_status_mail(self, template_xmlid):
        """Queue a status email for the customer (see Settings > Technical > Emails)."""
        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        if not template:
            return
        for ticket in self:
            if ticket.client_id.email:
                ticket._ensure_token()
                template.sudo().send_mail(ticket.id, force_send=False)

    # ----- Onchanges, create and write -----
    @api.onchange('client_id')
    def _onchange_client_id(self):
        if self.appareil_id and self.appareil_id.client_id != self.client_id:
            self.appareil_id = False

    @api.onchange('technicien_id')
    def _onchange_technicien_workload(self):
        tech = self.technicien_id
        if tech and tech.sav_overloaded:
            return {'warning': {
                'title': 'Technician workload',
                'message': "%s already has %d open tickets (limit: %d). "
                           "Consider assigning another technician."
                           % (tech.name, tech.sav_open_count, tech._sav_max_open_tickets()),
            }}

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') in ('New', 'Nouveau'):
                vals['name'] = self.env['ir.sequence'].next_by_code('sav.ticket') or 'New'
        tickets = super().create(vals_list)
        for ticket in tickets:
            if ticket.slot_id and ticket.slot_id.state == 'available':
                ticket.slot_id._book()
        tickets.filtered(lambda t: t.etat == 'rdv' and t.slot_id)._send_status_mail(
            'sav_workshop.mail_template_appointment')
        return tickets

    def write(self, vals):
        old_slots = self.mapped('slot_id') if 'slot_id' in vals else self.env['sav.slot']
        res = super().write(vals)
        if 'slot_id' in vals:
            old_slots._release()
            for ticket in self:
                if ticket.slot_id and ticket.slot_id.state == 'available':
                    ticket.slot_id._book()
        return res

    # ----- Workflow -----
    def action_collected(self):
        """The delivery service has picked the device up at the customer's address."""
        self._require_role('delivery', 'receptionist')
        for ticket in self:
            if ticket.etat != 'rdv':
                raise UserError("Only a ticket with an appointment can be marked as collected.")
        self.write({'etat': 'diagnostic', 'collected_date': fields.Datetime.now()})
        self._send_status_mail('sav_workshop.mail_template_collected')

    def action_diagnostic(self):
        """Walk-in customer: the device is received at the workshop."""
        self._require_role('receptionist', 'technician')
        self.write({'etat': 'diagnostic', 'collected_date': fields.Datetime.now()})

    def action_send_quote(self):
        self._require_role('technician')
        for ticket in self:
            if not ticket.technicien_id:
                raise UserError("Assign a technician before sending the quote.")
            if not ticket.diagnostic:
                raise UserError("Fill in the diagnosis before sending the quote.")
            if not (ticket.piece_ids or ticket.main_oeuvre):
                raise UserError("Add parts or a labor cost to build the quote.")
        self.write({'etat': 'devis', 'quote_sent_date': fields.Datetime.now()})
        for ticket in self:
            ticket._post_quote_message()

    def _post_quote_message(self):
        self.ensure_one()
        self._ensure_token()
        link = '%s/repair/track/%s' % (
            self.env['ir.config_parameter'].sudo().get_param('web.base.url', ''),
            self.access_token)
        body = Markup(
            "<p>Hello %s,</p><p>The quote for your repair %s is ready: repair cost %.2f, "
            "delivery fees %.2f.</p><p><a href=\"%s\">Review the quote and answer online</a>.</p>"
        ) % (self.client_id.name, self.name, self.total, self.delivery_fee, link)
        self.message_post(subject='Your repair quote %s' % self.name, body=body,
                          partner_ids=[self.client_id.id], subtype_xmlid='mail.mt_comment')

    def action_quote_accept(self, online=False):
        if not online:
            self._require_role('receptionist', 'technician')
        for ticket in self:
            if ticket.etat != 'devis':
                raise UserError("There is no quote waiting for an answer.")
        self.write({'etat': 'en_reparation'})
        for ticket in self:
            extra = {'author_id': ticket.client_id.id} if online else {}
            ticket.message_post(
                body="The customer accepted the quote%s." % (" online" if online else ""),
                **extra)

    def action_quote_reject(self, online=False):
        if not online:
            self._require_role('receptionist', 'technician')
        for ticket in self:
            if ticket.etat != 'devis':
                raise UserError("There is no quote waiting for an answer.")
        self.write({'etat': 'annule'})
        for ticket in self:
            if not ticket.facture_id:
                ticket._create_invoice(post=True)   # delivery fees only
        for ticket in self:
            extra = {'author_id': ticket.client_id.id} if online else {}
            ticket.message_post(
                body="The customer rejected the quote%s. The device must be returned; "
                     "only the delivery fees will be invoiced." % (" online" if online else ""),
                **extra)

    def action_pret(self):
        # The repair is finished: the parts leave the stock.
        self._require_role('technician')
        for ticket in self:
            ticket._consume_parts()
        self.write({'etat': 'pret'})
        for ticket in self:
            if not ticket.facture_id:
                ticket._create_invoice(post=True)
        self._send_status_mail('sav_workshop.mail_template_ready')

    def action_return(self):
        """The device is delivered back to the customer (repaired or not)."""
        self._require_role('delivery', 'receptionist')
        for ticket in self:
            if ticket.returned_date:
                raise UserError("This device has already been returned.")
            if ticket.etat not in ('pret', 'annule'):
                raise UserError("Only a repaired or a cancelled device can be returned.")
        now = fields.Datetime.now()
        for ticket in self:
            vals = {'returned_date': now}
            was_repaired = ticket.etat == 'pret'
            if was_repaired:
                vals['etat'] = 'livre'
            ticket.write(vals)
            if not ticket.facture_id:
                ticket._create_invoice(post=True)
            ticket.message_post(body="Device returned to the customer (%s)."
                                % ("repair completed" if was_repaired else "repair cancelled"))

    def action_annuler(self):
        self._require_role('receptionist')
        self.write({'etat': 'annule'})
        self.mapped('slot_id')._release()

    # ----- Website tracking -----
    def _tracking_steps(self):
        self.ensure_one()
        if self.etat == 'annule' and not self.collected_date:
            labels, current = ['Appointment booked', 'Cancelled'], 1
        elif self.etat == 'annule':
            labels = ['Appointment booked', 'Device collected', 'Diagnosis',
                      'Quote sent', 'Quote declined', 'Device returned']
            current = 6 if self.returned_date else 5
        else:
            labels = ['Appointment booked', 'Device collected', 'Diagnosis', 'Quote sent',
                      'Repair in progress', 'Ready', 'Delivered back']
            current = {'rdv': 0, 'recu': 1, 'diagnostic': 2, 'devis': 3,
                       'en_reparation': 4, 'pret': 5, 'livre': 7}.get(self.etat, 0)
        steps = []
        for index, label in enumerate(labels):
            status = 'done' if index < current else ('current' if index == current else 'todo')
            steps.append({'label': label, 'status': status})
        return steps

    def _tracking_message(self):
        self.ensure_one()
        messages = {
            'rdv': "Your appointment is booked. We will collect your device at the address you gave us.",
            'recu': "We have received your device.",
            'diagnostic': "Your device is with us. A technician is diagnosing it and preparing your quote.",
            'devis': "Your quote is ready. Please accept or decline it below.",
            'en_reparation': "You accepted the quote. Your device is being repaired.",
            'pret': "Your repair is finished. Your device will be delivered back to you.",
            'livre': "Your device has been delivered back to you. Thank you!",
        }
        if self.etat == 'annule':
            return ("The repair was cancelled and your device has been returned to you."
                    if self.returned_date else
                    "The repair was cancelled. Your device will be delivered back to you.")
        return messages.get(self.etat, '')

    # ----- Stock -----
    def _consume_parts(self):
        """Deduct the storable parts of the ticket from the stock (once per ticket)."""
        self.ensure_one()
        if self.stock_picking_id:
            return
        parts = self.piece_ids.filtered(
            lambda p: p.product_id.is_storable and p.quantite > 0)
        if not parts:
            return
        picking_type = self.env['stock.picking.type'].search([
            ('code', '=', 'outgoing'),
            ('company_id', '=', self.company_id.id),
        ], limit=1)
        if not picking_type:
            raise UserError("No delivery operation type found. Check the Inventory configuration.")
        src = picking_type.default_location_src_id
        dest = self.env.ref('stock.stock_location_customers')

        shortages = []
        for part in parts:
            available = part.product_id.with_context(location=src.id).qty_available
            if available < part.quantite:
                shortages.append("%s (available: %s, needed: %s)"
                                 % (part.product_id.display_name, available, part.quantite))
        if shortages:
            raise UserError("Not enough stock to finish this repair:\n- %s\n"
                            "Order the missing parts first." % "\n- ".join(shortages))

        picking = self.env['stock.picking'].sudo().create({
            'picking_type_id': picking_type.id,
            'partner_id': self.client_id.id,
            'origin': self.name,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'move_ids': [(0, 0, {
                'name': part.product_id.display_name,
                'product_id': part.product_id.id,
                'product_uom_qty': part.quantite,
                'product_uom': part.product_id.uom_id.id,
                'location_id': src.id,
                'location_dest_id': dest.id,
            }) for part in parts],
        })
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_immediate=True, skip_backorder=True,
                             skip_sms=True).button_validate()
        if picking.state != 'done':
            raise UserError("The stock move could not be validated automatically. "
                            "Check Inventory > Transfers (%s)." % picking.name)
        self.stock_picking_id = picking

    # ----- Purchases -----
    def action_commander_pieces(self):
        self.ensure_one()
        self._require_role('technician')
        active_orders = self.purchase_ids.filtered(lambda o: o.state != 'cancel')
        if active_orders:
            raise UserError(
                "A purchase order already exists for this ticket (%s). "
                "Cancel it first if you need a new one."
                % ", ".join(active_orders.mapped('name')))
        if not self.piece_ids:
            raise UserError("Add the parts to order first.")
        if not self.fournisseur_id:
            raise UserError("Choose a vendor.")
        lines = [(0, 0, {
            'product_id': piece.product_id.id,
            'name': piece.product_id.display_name,
            'product_qty': piece.quantite,
        }) for piece in self.piece_ids]
        order = self.env['purchase.order'].create({
            'partner_id': self.fournisseur_id.id,
            'sav_ticket_id': self.id,
            'order_line': lines,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': 'Purchase Order',
            'res_model': 'purchase.order',
            'res_id': order.id,
            'view_mode': 'form',
        }

    def action_voir_achats(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Purchases',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('sav_ticket_id', '=', self.id)],
        }

    # ----- Invoicing -----
    def _invoice_lines(self):
        """Repair completed: parts + labor + delivery fees. Repair cancelled: delivery fees only."""
        self.ensure_one()
        lines = []
        if self.etat != 'annule':
            for piece in self.piece_ids:
                lines.append((0, 0, {
                    'product_id': piece.product_id.id,
                    'name': piece.product_id.display_name,
                    'quantity': piece.quantite,
                    'price_unit': piece.prix_unitaire,
                }))
            if self.main_oeuvre:
                lines.append((0, 0, {
                    'name': 'Labor - %s' % self.name,
                    'quantity': 1,
                    'price_unit': self.main_oeuvre,
                }))
        if self.delivery_fee:
            lines.append((0, 0, {
                'name': 'Delivery fees - %s' % self.name,
                'quantity': 1,
                'price_unit': self.delivery_fee,
            }))
        return lines

    def _create_invoice(self, post=False):
        self.ensure_one()
        lines = self._invoice_lines()
        if not lines:
            return False
        invoice = self.env['account.move'].sudo().create({
            'move_type': 'out_invoice',
            'partner_id': self.client_id.id,
            'invoice_origin': self.name,
            'invoice_line_ids': lines,
        })
        self.facture_id = invoice
        if post:
            try:
                with self.env.cr.savepoint():
                    invoice.action_post()
            except Exception:
                self.message_post(body="The invoice was created as a draft: please confirm it in Accounting.")
        return invoice

    def action_register_payment(self):
        """Cash or card payment collected at delivery (delivery agent or receptionist)."""
        self.ensure_one()
        self._require_role('delivery', 'receptionist')
        if not self.facture_id or self.payment_state not in ('not_paid', 'partial'):
            raise UserError("There is no invoice waiting for a payment on this ticket.")
        return {
            'type': 'ir.actions.act_window',
            'name': 'Record Payment',
            'res_model': 'sav.payment.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_ticket_id': self.id, 'default_amount': self.amount_due},
        }

    def action_create_invoice(self):
        self.ensure_one()
        self._require_role('receptionist')
        if self.facture_id:
            raise UserError("An invoice already exists for this ticket.")
        if not self._create_invoice():
            raise UserError("Nothing to invoice: add parts, a labor cost or delivery fees first.")
        return self.action_view_invoice()

    def action_view_invoice(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Invoice',
            'res_model': 'account.move',
            'res_id': self.facture_id.id,
            'view_mode': 'form',
        }
