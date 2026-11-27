from odoo import models, fields


class SavAppareil(models.Model):
    _name = 'sav.appareil'
    _description = 'Customer Device'

    name = fields.Char(string='Device Name', required=True)
    marque = fields.Char(string='Brand')
    numero_serie = fields.Char(string='Serial Number')
    type_appareil = fields.Selection(
        [
            ('telephone', 'Phone'),
            ('ordinateur', 'Computer'),
            ('electromenager', 'Appliance'),
            ('autre', 'Other'),
        ],
        string='Device Type',
        default='telephone',
    )
    client_id = fields.Many2one('res.partner', string='Customer', required=True)
