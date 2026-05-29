import streamlit as st
import pandas as pd
import psycopg2
import re
import time
import requests
import json
import os
import base64
from psycopg2.extras import execute_values, execute_batch
from psycopg2 import pool
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

# Increase pandas styler cell limit for large dataframes
pd.set_option("styler.render.max_elements", 500000)

# =============================================================================
# 1. CONFIGURATION & PAGE SETUP
# =============================================================================

st.set_page_config(page_title="Equali - Treasury Tool", layout="wide", page_icon="https://i.postimg.cc/Jzdpsn7n/equali-chiquito.png")

def safe_cast(val):
    """Converts NumPy types to standard Python types for database compatibility."""
    if hasattr(val, "item"):
        return val.item()
    return val

# =============================================================================
# EMAIL NOTIFICATION FUNCTIONS
# =============================================================================

def send_invoice_request_confirmation(recipient_email, request_data):
    """Send confirmation email when invoice request is submitted."""
    try:
        tenant_id = st.secrets["email"]["tenant_id"]
        client_id = st.secrets["email"]["client_id"]
        client_secret = st.secrets["email"]["client_secret"]
        sender_email = st.secrets["email"]["sender_email"]
        
        # Get access token
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        token_data = {
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret,
            'scope': 'https://graph.microsoft.com/.default'
        }
        
        token_response = requests.post(token_url, data=token_data)
        token_response.raise_for_status()
        access_token = token_response.json()['access_token']
        
        # Build detailed invoice request summary
        our_ref = request_data.get('our_ref', 'N/A')
        invoice_to = request_data.get('invoice_to', 'N/A')
        service_type = request_data.get('service_type', 'N/A')
        
        # Build HTML sections based on what data is available
        details_html = f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td colspan="2" style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">General Information</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd; width: 40%;"><strong>Request Date:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('request_date', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Our Reference:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{our_ref}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Your Reference:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('your_ref', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Invoice To:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{invoice_to}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Send Invoice To:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('send_to', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Recovery Group:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('recovery_group', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Service Type:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{service_type}</td></tr>
            </table>
        """
        
        # Add financial details if available
        if request_data.get('recovered_amount') or request_data.get('received_amount'):
            details_html += f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td colspan="2" style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">Financial Details</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd; width: 40%;"><strong>Currency:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('currency', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Recovered Amount:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('recovered_amount', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Received Amount:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('received_amount', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Received On:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('received_on', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Credited In:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('credited_in', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Barbuss Fees:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('barbuss_fees', 'N/A')}</td></tr>
            </table>
            """
        
        # Add party details if available
        if request_data.get('assured') or request_data.get('payer'):
            details_html += f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td colspan="2" style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">Party Details</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd; width: 40%;"><strong>Assured:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('assured', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Payer:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('payer', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Transfer To:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('transfer_to', 'N/A')}</td></tr>
            </table>
            """
        
        # Add TPE details if applicable
        if request_data.get('tpe') == 'YES':
            details_html += f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td colspan="2" style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">Third Party Expenses</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd; width: 40%;"><strong>TPE Amount:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('tpe_amount', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Surveyor Invoice:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('surveyor_invoice', 'N/A')}</td></tr>
            </table>
            """
        
        # Add credit note details if applicable
        if request_data.get('credit_note_reason'):
            details_html += f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td colspan="2" style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">Credit Note Details</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd; width: 40%;"><strong>Reason:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('credit_note_reason', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Cancels Invoice:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('cancels_invoice', 'N/A')}</td></tr>
            </table>
            """
        
        # Add comments if available
        if request_data.get('comments'):
            details_html += f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">Comments</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('comments', 'N/A')}</td></tr>
            </table>
            """
        
        # Prepare email
        email_msg = {
            "message": {
                "subject": f"Invoice Request Received - Ref: {our_ref}",
                "body": {
                    "contentType": "HTML",
                    "content": f"""
                        <html>
                          <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                            <div style="max-width: 800px; margin: 0 auto; padding: 20px;">
                              <h2 style="color: #0066cc;">Invoice Request Confirmation</h2>
                              <p>Dear User,</p>
                              <p>Your invoice request has been successfully received and is being processed. Below is a copy of your submission:</p>
                              <div style="margin: 20px 0;">
                                {details_html}
                              </div>
                              <div style="background-color: #e8f4f8; padding: 15px; border-left: 4px solid #0066cc; margin: 20px 0;">
                                <p style="margin: 5px 0;"><strong>📌 You will be notified when your invoice number is assigned.</strong></p>
                              </div>
                              <p style="margin-top: 30px;">Best regards,<br>Barbuss Team</p>
                            </div>
                          </body>
                        </html>
                    """
                },
                "toRecipients": [
                    {
                        "emailAddress": {
                            "address": recipient_email
                        }
                    }
                ]
            },
            "saveToSentItems": "true"
        }
        
        # Send email via Graph API
        graph_url = f"https://graph.microsoft.com/v1.0/users/{sender_email}/sendMail"
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        response = requests.post(graph_url, headers=headers, json=email_msg)
        response.raise_for_status()
        
        return True
        
    except Exception as e:
        st.warning(f"Email notification could not be sent: {e}")
        return False

def send_invoice_ready_notification(recipient_email, invoice_number, our_ref, invoice_to):
    """Send notification when invoice number is assigned."""
    try:
        tenant_id = st.secrets["email"]["tenant_id"]
        client_id = st.secrets["email"]["client_id"]
        client_secret = st.secrets["email"]["client_secret"]
        sender_email = st.secrets["email"]["sender_email"]
        
        # Get access token
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        token_data = {
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret,
            'scope': 'https://graph.microsoft.com/.default'
        }
        
        token_response = requests.post(token_url, data=token_data)
        token_response.raise_for_status()
        access_token = token_response.json()['access_token']
        
        # Prepare email
        email_msg = {
            "message": {
                "subject": f"Invoice Ready - #{invoice_number} (Ref: {our_ref})",
                "body": {
                    "contentType": "HTML",
                    "content": f"""
                        <html>
                          <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                            <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
                              <h2 style="color: #00aa00;">Your Invoice is Ready</h2>
                              <p>Dear User,</p>
                              <p>Your invoice request has been processed and your invoice number has been assigned.</p>
                              <div style="background-color: #f0f8f0; padding: 15px; border-left: 4px solid #00aa00; margin: 20px 0;">
                                <p style="margin: 5px 0;"><strong>Invoice Number:</strong> {invoice_number}</p>
                                <p style="margin: 5px 0;"><strong>Reference:</strong> {our_ref}</p>
                                <p style="margin: 5px 0;"><strong>Invoice To:</strong> {invoice_to}</p>
                              </div>
                              <p>You can now access your invoice in the system.</p>
                              <p style="margin-top: 30px;">Best regards,<br>Barbuss Team</p>
                            </div>
                          </body>
                        </html>
                    """
                },
                "toRecipients": [
                    {
                        "emailAddress": {
                            "address": recipient_email
                        }
                    }
                ]
            },
            "saveToSentItems": "true"
        }
        
        # Send email via Graph API
        graph_url = f"https://graph.microsoft.com/v1.0/users/{sender_email}/sendMail"
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        response = requests.post(graph_url, headers=headers, json=email_msg)
        response.raise_for_status()
        
        return True
        
    except Exception as e:
        st.warning(f"Email notification could not be sent: {e}")
        return False

def send_credit_note_ready_notification(recipient_email, credit_note_number, our_ref, invoice_to):
    """Send notification when credit note number is assigned."""
    try:
        tenant_id = st.secrets["email"]["tenant_id"]
        client_id = st.secrets["email"]["client_id"]
        client_secret = st.secrets["email"]["client_secret"]
        sender_email = st.secrets["email"]["sender_email"]
        
        # Get access token
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        token_data = {
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret,
            'scope': 'https://graph.microsoft.com/.default'
        }
        
        token_response = requests.post(token_url, data=token_data)
        token_response.raise_for_status()
        access_token = token_response.json()['access_token']
        
        # Prepare email
        email_msg = {
            "message": {
                "subject": f"Credit Note Ready - #{credit_note_number} (Ref: {our_ref})",
                "body": {
                    "contentType": "HTML",
                    "content": f"""
                        <html>
                          <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                            <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
                              <h2 style="color: #ff8800;">Your Credit Note is Ready</h2>
                              <p>Dear User,</p>
                              <p>Your credit note request has been processed and your credit note number has been assigned.</p>
                              <div style="background-color: #fff8f0; padding: 15px; border-left: 4px solid #ff8800; margin: 20px 0;">
                                <p style="margin: 5px 0;"><strong>Credit Note Number:</strong> {credit_note_number}</p>
                                <p style="margin: 5px 0;"><strong>Reference:</strong> {our_ref}</p>
                                <p style="margin: 5px 0;"><strong>Credit Note To:</strong> {invoice_to}</p>
                              </div>
                              <p>You can now access your credit note in the system.</p>
                              <p style="margin-top: 30px;">Best regards,<br>Barbuss Team</p>
                            </div>
                          </body>
                        </html>
                    """
                },
                "toRecipients": [
                    {
                        "emailAddress": {
                            "address": recipient_email
                        }
                    }
                ]
            },
            "saveToSentItems": "true"
        }
        
        # Send email via Graph API
        graph_url = f"https://graph.microsoft.com/v1.0/users/{sender_email}/sendMail"
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        response = requests.post(graph_url, headers=headers, json=email_msg)
        response.raise_for_status()
        
        return True
        
    except Exception as e:
        st.warning(f"Email notification could not be sent: {e}")
        return False

def send_scl_invoice_notification(request_data):
    """Send notification to Karen Rivera when an SCL invoice request is submitted."""
    try:
        tenant_id = st.secrets["email"]["tenant_id"]
        client_id = st.secrets["email"]["client_id"]
        client_secret = st.secrets["email"]["client_secret"]
        sender_email = st.secrets["email"]["sender_email"]
        
        # Get access token
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        token_data = {
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret,
            'scope': 'https://graph.microsoft.com/.default'
        }
        
        token_response = requests.post(token_url, data=token_data)
        token_response.raise_for_status()
        access_token = token_response.json()['access_token']
        
        our_ref = request_data.get('our_ref', 'N/A')
        invoice_to = request_data.get('invoice_to', 'N/A')
        
        details_html = f"""
            <table style="width: 100%; border-collapse: collapse; margin: 10px 0;">
              <tr style="background-color: #f0f0f0;">
                <td colspan="2" style="padding: 10px; font-weight: bold; border: 1px solid #ddd;">New SCL Invoice Request</td>
              </tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd; width: 40%;"><strong>Request Date:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('request_date', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Our Reference:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{our_ref}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Your Reference:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('your_ref', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Invoice To:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{invoice_to}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Send Invoice To:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('send_to', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Service Type:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('service_type', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Assured:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('assured', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Currency:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('currency', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Recovered Amount:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('recovered_amount', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Received Amount:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('received_amount', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Received On:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('received_on', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Credited In:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('credited_in', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Payer:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('payer', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Transfer To:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('transfer_to', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Barbuss Fees:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('barbuss_fees', 'N/A')}</td></tr>
              <tr><td style="padding: 8px; border: 1px solid #ddd;"><strong>Comments:</strong></td><td style="padding: 8px; border: 1px solid #ddd;">{request_data.get('comments', 'N/A')}</td></tr>
            </table>
        """
        
        email_msg = {
            "message": {
                "subject": f"New SCL Invoice Request - Ref: {our_ref}",
                "body": {
                    "contentType": "HTML",
                    "content": f"""
                        <html>
                          <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                            <div style="max-width: 800px; margin: 0 auto; padding: 20px;">
                              <h2 style="color: #0066cc;">New SCL Invoice Request</h2>
                              <p>A new invoice request has been submitted for the SCL recovery group. Please find the details below:</p>
                              <div style="margin: 20px 0;">
                                {details_html}
                              </div>
                              <p style="margin-top: 30px;">Best regards,<br>Barbuss Team</p>
                            </div>
                          </body>
                        </html>
                    """
                },
                "toRecipients": [
                    {
                        "emailAddress": {
                            "address": "karen.rivera@barbuss.com"
                        }
                    }
                ]
            },
            "saveToSentItems": "true"
        }
        
        graph_url = f"https://graph.microsoft.com/v1.0/users/{sender_email}/sendMail"
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        response = requests.post(graph_url, headers=headers, json=email_msg)
        response.raise_for_status()
        
        return True
        
    except Exception as e:
        st.warning(f"SCL notification could not be sent: {e}")
        return False

# =============================================================================
# ODOO 17 CLOUD INTEGRATION
# =============================================================================

class _OdooClient:
    """Minimal Odoo 17 JSON-RPC client using API-key authentication."""

    def __init__(self, url, db, username, api_key):
        self.url = url.rstrip("/")
        self.db = db
        self.username = username
        self.api_key = api_key
        self.uid = None
        self._request_id = 0

    def _jsonrpc(self, service, method, args):
        """Send a JSON-RPC request to the Odoo server."""
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": service,
                "method": method,
                "args": args,
            },
            "id": self._request_id,
        }
        resp = requests.post(
            f"{self.url}/jsonrpc",
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        result = resp.json()
        if result.get("error"):
            err = result["error"]
            # Extract readable message from Odoo error structure
            err_data = err.get("data", {})
            err_msg = err_data.get("message") or err.get("message", str(err))
            err_name = err_data.get("name", "")
            raise Exception(f"Odoo: {err_name}: {err_msg}" if err_name else f"Odoo: {err_msg}")
        return result.get("result")

    def authenticate(self):
        """Authenticate and store uid. Uses API key as password."""
        self.uid = self._jsonrpc("common", "authenticate", [
            self.db, self.username, self.api_key, {}
        ])
        if not self.uid:
            raise Exception("Odoo authentication failed. Check credentials.")
        return self.uid

    def execute_kw(self, model, method, args, kwargs=None):
        """Execute a method on an Odoo model."""
        if self.uid is None:
            self.authenticate()
        return self._jsonrpc("object", "execute_kw", [
            self.db, self.uid, self.api_key,
            model, method, args, kwargs or {}
        ])

    def create_invoice(self, partner_id, invoice_date, currency_id, journal_id,
                       invoice_line_vals, move_type="out_invoice", ref=None,
                       company_id=None, extra_vals=None):
        """Create a draft invoice (account.move) in Odoo."""
        vals = {
            "move_type": move_type,
            "partner_id": partner_id,
            "invoice_date": str(invoice_date) if invoice_date else False,
            "currency_id": currency_id,
            "journal_id": journal_id,
            "invoice_line_ids": [(0, 0, line) for line in invoice_line_vals],
        }
        if ref:
            vals["ref"] = ref
        if company_id:
            vals["company_id"] = company_id
        if extra_vals:
            vals.update(extra_vals)
        ctx = {}
        if company_id:
            ctx["allowed_company_ids"] = [company_id]
        return self.execute_kw("account.move", "create", [vals], {"context": ctx} if ctx else None)

    def attach_file(self, move_id, filename, file_bytes, company_id=None):
        """Attach a file to an account.move in Odoo via ir.attachment."""
        vals = {
            "name": filename,
            "res_model": "account.move",
            "res_id": move_id,
            "datas": base64.b64encode(file_bytes).decode(),
            "type": "binary",
        }
        ctx = {"allowed_company_ids": [company_id]} if company_id else {}
        return self.execute_kw("ir.attachment", "create", [vals], {"context": ctx} if ctx else None)

    def read_invoice(self, move_id, fields=None):
        """Read an invoice by its ID."""
        if fields is None:
            fields = ["name", "state", "payment_state", "amount_total", "amount_residual"]
        result = self.execute_kw("account.move", "read", [[move_id]], {"fields": fields})
        return result[0] if result else None

    def search_read_invoices(self, domain, fields=None, limit=100):
        """Search and read invoices matching a domain."""
        if fields is None:
            fields = ["id", "name", "state", "payment_state", "amount_total"]
        return self.execute_kw("account.move", "search_read", [domain],
                               {"fields": fields, "limit": limit})

    def get_currency_id(self, currency_name):
        """Look up a currency ID by its name (e.g., 'USD')."""
        result = self.execute_kw("res.currency", "search", [[["name", "=", currency_name]]])
        return result[0] if result else False

    def get_document_type_id(self, name_ilike, company_id=None):
        """Look up an l10n_latam.document.type ID by partial name match. Returns ID or None."""
        ctx = {"allowed_company_ids": [company_id]} if company_id else {}
        for term in [name_ilike, name_ilike.replace("exportacion", "exportación")]:
            result = self.execute_kw(
                "l10n_latam.document.type", "search",
                [[["name", "ilike", term]]],
                {"limit": 1, "context": ctx}
            )
            if result:
                return result[0]
        return None

    def get_product_id(self, default_code=None, name_ilike=None, company_id=None):
        """Look up a product by code or partial name. Returns (id, name) or (None, None)."""
        ctx = {"allowed_company_ids": [company_id]} if company_id else {}
        if default_code:
            result = self.execute_kw(
                "product.product", "search_read",
                [[["default_code", "=", default_code]]],
                {"fields": ["id", "name"], "limit": 1, "context": ctx}
            )
            if result:
                return result[0]["id"], result[0]["name"]
        if name_ilike:
            result = self.execute_kw(
                "product.product", "search_read",
                [[["name", "ilike", name_ilike]]],
                {"fields": ["id", "name"], "limit": 1, "context": ctx}
            )
            if result:
                return result[0]["id"], result[0]["name"]
        return None, None

    def get_analytic_account_id(self, name_ilike=None, code=None, company_id=None):
        """Look up an account.analytic.account ID by code + name, code only, or name only."""
        ctx = {"allowed_company_ids": [company_id]} if company_id else {}
        if code and name_ilike:
            result = self.execute_kw("account.analytic.account", "search",
                                     [[["code", "=", code], ["name", "ilike", name_ilike]]],
                                     {"limit": 1, "context": ctx})
            if result:
                return result[0]
        if code:
            result = self.execute_kw("account.analytic.account", "search",
                                     [[["code", "=", code]]], {"limit": 1, "context": ctx})
            if result:
                return result[0]
        if name_ilike:
            result = self.execute_kw("account.analytic.account", "search",
                                     [[["name", "ilike", name_ilike]]], {"limit": 1, "context": ctx})
            if result:
                return result[0]
        return None

    def search_partner(self, client_name, vat=None, company_id=None):
        """Search res.partner by name (ilike) or VAT. Returns partner ID or None.

        If company_id is provided, only returns partners compatible with that
        company (partner.company_id = company_id OR partner.company_id = False).
        """
        if not client_name and not vat:
            return None
        # Company filter: partner must belong to same company or be shared
        co_filter = []
        if company_id:
            co_filter = ["|", ["company_id", "=", company_id], ["company_id", "=", False]]
        # Try exact VAT match first (most reliable)
        if vat:
            clean_vat = vat.strip().replace("-", "").replace(" ", "")
            if clean_vat:
                domain = [["vat", "=", clean_vat], ["is_company", "=", True]] + co_filter
                ids = self.execute_kw("res.partner", "search", [domain], {"limit": 1})
                if ids:
                    return ids[0]
        # Try exact name match
        if client_name:
            name = client_name.strip()
            domain = [["name", "=ilike", name], ["is_company", "=", True]] + co_filter
            ids = self.execute_kw("res.partner", "search", [domain], {"limit": 1})
            if ids:
                return ids[0]
            # Try partial name match with progressive fallback.
            # Strip punctuation so tokens like 'S.A.' or 'S.A' become 'SA' and get
            # dropped by the length filter — they cause false negatives because
            # some Odoo records store the same name without punctuation.
            # Suffixes like '-Belgium-' may exist in the submitted name but not in
            # Odoo, so we retry dropping tokens from the right until we get a hit.
            parts = []
            for p in name.split():
                cleaned = re.sub(r"[^\w]", "", p, flags=re.UNICODE)
                if len(cleaned) > 3:
                    parts.append(cleaned)
            while parts:
                domain = [["is_company", "=", True]] + [["name", "ilike", p] for p in parts] + co_filter
                ids = self.execute_kw("res.partner", "search", [domain], {"limit": 1})
                if ids:
                    return ids[0]
                parts.pop()
        return None


# --- Odoo Configuration ---

# Staging Odoo IDs — per-company mapping (multi-company instance)
# partner_id=2287 is a fallback test partner; real flow resolves by client name dynamically.
# product_id removed — causes cross-company conflicts in multi-company setup.
# Each region maps to its own Odoo company with matching journal + account + company_id.
ODOO_ENTITY_MAP = {
    "global": {"company_id": 2,  "partner_id": 2287, "journal_id": 75,  "account_id": 447},   # BARBUSS (GLOBAL) S.A. – Exterior (es_AR) / Ventas Exentas
    "scl":    {"company_id": 3,  "partner_id": 2287, "journal_id": 35,  "account_id": 1027},  # BARBUSS (SCL) SPA – INV / Ingresos por Consultoría
    "and":    {"company_id": 4,  "partner_id": 2287, "journal_id": 28,  "account_id": 710},   # BARBUSS (AND) S.A.S. – INV / Asesorías
    "df":     {"company_id": 5,  "partner_id": 2287, "journal_id": 20,  "account_id": 521, "tpe_account_id": 4225},   # BARBUSS DF – INV / Ventas y/o servicios gravados; TPE → 21110600 Third Party Expense DF
    "ba":     {"company_id": 1,  "partner_id": 2287, "journal_id": 101, "account_id": 78},    # BARBUSS (BA) S.A. – Venta Electrónica / Venta de servicios
    "liq":    {"company_id": 10, "partner_id": 2287, "journal_id": 163, "account_id": 4463, "currency": "UF"},  # BARBUSS LIQUIDADORES – INV / Ingresos por Consultoría; amounts in UF
}

# Maps Suite form's recovery_group free-text values to ODOO_ENTITY_MAP keys.
# Normalisation: strip + lower before lookup.
SUITE_RECOVERY_GROUP_MAP = {
    "global":       "global",
    "scl":          "scl",
    "and":          "and",
    "anr":          "and",   # ANR shares AND entity in Odoo
    "df":           "df",
    "ba":           "ba",
    "liquidadores": "liq",
    "liq":          "liq",
    "sar":          "global",
    "lon":          "global",
    "af":           "global",
    "sp":           "ba",
}

# TODO: Map Equali currency strings to Odoo res.currency names
ODOO_CURRENCY_MAP = {
    "USD": "USD",
    "EUR": "EUR",
    "ARS": "ARS",
    "CLP": "CLP",
    "COP": "COP",
    "MXN": "MXN",
    "BRL": "BRL",
    "ZAR": "ZAR",
    "GBP": "GBP",
    "UF": "UF",
    "CLF": "CLF",
}


def get_odoo_client():
    """Get an authenticated Odoo client instance. Returns None if not configured."""
    try:
        # Try st.secrets first, fall back to env vars
        try:
            url = st.secrets["odoo"]["url"]
            db = st.secrets["odoo"]["db"]
            username = st.secrets["odoo"]["username"]
            api_key = st.secrets["odoo"]["api_key"]
        except (KeyError, FileNotFoundError):
            url = os.getenv("ODOO_URL", "")
            db = os.getenv("ODOO_DB", "")
            username = os.getenv("ODOO_USERNAME", "")
            api_key = os.getenv("ODOO_API_KEY", "")

        if not all([url, db, username, api_key]):
            return None

        client = _OdooClient(url, db, username, api_key)
        client.authenticate()
        return client
    except Exception as e:
        st.warning(f"Odoo connection failed: {e}")
        return None


def push_invoice_to_odoo(region, request_data, local_record_id, attachments=None):
    """Push an invoice request to Odoo as a draft invoice.

    The partner (customer) is resolved dynamically from request_data:
      1. Search Odoo res.partner by VAT/CUIT (from 'invoice_to' field)
      2. Search by client name (exact, then partial)
      3. Fall back to the default partner_id in ODOO_ENTITY_MAP

    Returns the Odoo account.move ID on success, or None on failure/skip.
    """
    entity = ODOO_ENTITY_MAP.get(region, {})
    default_partner_id = entity.get("partner_id")
    journal_id = entity.get("journal_id")
    account_id = entity.get("account_id")
    tpe_account_id = entity.get("tpe_account_id")
    company_id = entity.get("company_id")

    # Skip if journal is not configured
    if not journal_id:
        st.toast(f"⚠️ Odoo skip [{region.upper()}]: no journal configured", icon="⚠️")
        return None

    client = get_odoo_client()
    if client is None:
        st.toast(f"⚠️ Odoo skip [{region.upper()}]: could not connect to Odoo", icon="⚠️")
        return None

    try:
        # --- Resolve partner dynamically from request data ---
        # Collect client name and VAT/CUIT from the various field names used across regions
        client_name = None
        client_vat = None
        for name_field in ["invoice_to", "invoice_to_name", "cliente", "cliente_tpe"]:
            val = request_data.get(name_field)
            if val and val != "N/A":
                client_name = str(val).strip()
                break
        for vat_field in ["invoice_to", "cliente_cuit"]:
            val = request_data.get(vat_field, "")
            # Extract CUIT-like numbers (11+ digits) from the field value
            digits = re.findall(r'\d{2,}', str(val).replace("-", ""))
            joined = "".join(digits)
            if len(joined) >= 11:
                client_vat = joined
                break

        st.toast(f"🔍 Searching partner: name='{client_name}', vat={client_vat}, company_id={company_id}", icon="🔍")
        partner_id = client.search_partner(client_name, vat=client_vat, company_id=company_id)
        if not partner_id:
            # Partner not found compatible with this company — check if it exists in another company
            wrong_company_partner = None
            if client_name or client_vat:
                no_filter_id = client.search_partner(client_name, vat=client_vat, company_id=None)
                if no_filter_id:
                    try:
                        p_info = client.execute_kw("res.partner", "read", [[no_filter_id]],
                            {"fields": ["name", "company_id"]})
                        if p_info:
                            wrong_company_partner = p_info[0]
                    except Exception:
                        pass
            if wrong_company_partner:
                wrong_co = wrong_company_partner.get("company_id")
                msg = (f"Partner '{wrong_company_partner.get('name')}' (id={no_filter_id}) "
                       f"exists in Odoo but belongs to company {wrong_co}, not company {company_id} ({region.upper()}). "
                       f"Fix the partner's company in Odoo (set to '{region.upper()}' or shared/False).")
            else:
                msg = f"No partner found in Odoo for name='{client_name}', vat={client_vat} in company {company_id} ({region.upper()})."
            st.toast(f"⚠️ Odoo skip [{region.upper()}]: {msg}", icon="⚠️")
            st.warning(f"Odoo skip [{region.upper()}]: {msg}")
            return None

        # Diagnostic: show resolved partner details
        try:
            p_info = client.execute_kw("res.partner", "read", [[partner_id]], {"fields": ["name", "company_id", "parent_id"]})
            if p_info:
                p = p_info[0]
                st.toast(f"🔍 Using partner: id={partner_id}, name={p.get('name')}, company_id={p.get('company_id')}, parent={p.get('parent_id')}", icon="🔍")
        except Exception:
            pass

        # --- Resolve currency ---
        # Priority: explicit request_data["currency"] > entity default > "USD"
        currency_name = request_data.get("currency") or entity.get("currency") or "USD"
        odoo_currency_name = ODOO_CURRENCY_MAP.get(currency_name, currency_name)
        currency_id = client.get_currency_id(odoo_currency_name)
        if not currency_id:
            currency_id = client.get_currency_id("USD")  # fallback

        # --- Detect credit note early so amount logic can be skipped ---
        service_type_upper = str(request_data.get("service_type", "")).upper()
        is_credit_note = service_type_upper in ("CREDIT NOTE", "NOTA DE CREDITO", "NOTA DE CRÉDITO")

        # --- Build invoice line(s) ---
        lines = []
        amount = 0.0
        detected_currency = None
        # BA: monto_facturar first, fall back to monto_recuperado; global uses barbuss_fees/recovered_amount
        amount_fields = (
            ["monto_facturar", "monto_recuperado", "barbuss_fees", "recovered_amount",
             "monto_honorarios_uf", "honorarios_recupero", "monto_adelanto"]
            if region == "ba"
            else ["barbuss_fees", "recovered_amount", "monto_recuperado",
                  "monto_facturar", "monto_honorarios_uf", "honorarios_recupero",
                  "honorarios_claims_coordination", "servicios_liability", "monto_adelanto"]
        )
        for field in amount_fields:
            raw = request_data.get(field)
            if raw and str(raw).strip().upper() not in ("", "N/A", "NO"):
                try:
                    raw_str = str(raw).strip()
                    # Detect currency code embedded in the value (e.g. "1000 COP", "USD 500")
                    cur_match = re.search(r'\b([A-Za-z]{3})\b', raw_str)
                    if cur_match and cur_match.group(1).upper() in ODOO_CURRENCY_MAP:
                        detected_currency = cur_match.group(1).upper()
                    # Strip currency text and non-numeric chars
                    cleaned = re.sub(r'[^\d.,]', '', raw_str)
                    # Disambiguate thousands vs decimal separators by which comes last.
                    # US/EN: "5,000.00" → last sep is '.' → strip commas only
                    # European: "1.500,50" → last sep is ',' → strip dots, comma→dot
                    if ',' in cleaned and '.' in cleaned:
                        last_comma = cleaned.rfind(',')
                        last_dot = cleaned.rfind('.')
                        if last_dot > last_comma:
                            # US format: comma is thousands separator
                            cleaned = cleaned.replace(',', '')
                        else:
                            # European format: dot is thousands separator
                            cleaned = cleaned.replace('.', '').replace(',', '.')
                    elif ',' in cleaned:
                        cleaned = cleaned.replace(',', '.')
                    amount = float(cleaned)
                except (ValueError, TypeError):
                    pass
                if amount > 0:
                    break

        # Override currency if detected from amount field text
        if detected_currency:
            odoo_cur = ODOO_CURRENCY_MAP.get(detected_currency, detected_currency)
            new_cid = client.get_currency_id(odoo_cur)
            if new_cid:
                currency_id = new_cid

        if amount > 0 or is_credit_note:
            line_vals = {
                "name": f"Invoice - Ref: {request_data.get('our_ref', 'N/A')} [{region.upper()}]",
                "quantity": 1,
                "price_unit": 0.0 if is_credit_note else amount,
            }
            if account_id:
                line_vals["account_id"] = account_id
            if region == "global" and (str(request_data.get("service_type", "")).upper() == "RECOVERY" or is_credit_note):
                product_id, product_name_odoo = client.get_product_id(name_ilike="Honorarios profesionales por gestión de recupero", company_id=company_id)
                if product_id:
                    line_vals["product_id"] = product_id
                    line_vals["name"] = product_name_odoo
                _ref_for_analytic = next(
                    (str(r).strip() for r in [
                        request_data.get("scl_ref"),
                        request_data.get("our_ref"),
                        request_data.get("nuestra_referencia"),
                        request_data.get("referencia_barbuss"),
                    ] if r and str(r).strip() and str(r).strip() != "N/A"),
                    ""
                )
                _ref_prefix = _ref_for_analytic.split("-")[0].upper() if _ref_for_analytic else ""
                analytic_id = None
                if _ref_prefix:
                    analytic_id = client.get_analytic_account_id(code="LR", name_ilike=f"a. Legal Recovery {_ref_prefix}", company_id=company_id)
                if not analytic_id:
                    analytic_id = client.get_analytic_account_id(code="LR", name_ilike="a. Legal Recovery", company_id=company_id)
                if analytic_id:
                    line_vals["analytic_distribution"] = {str(analytic_id): 100}
            if region == "scl" and str(request_data.get("service_type", "")).upper() in ("FACTURA", "NOTA DE CREDITO", "FACTURA DE VENTA"):
                scl_product_id, scl_product_name_odoo = client.get_product_id(name_ilike="Honorarios profesionales por gestión de recupero", company_id=company_id)
                if scl_product_id:
                    line_vals["product_id"] = scl_product_id
                    line_vals["name"] = scl_product_name_odoo
            if region == "ba":
                servicio = str(request_data.get("servicio_facturar", "")).strip()
                if servicio:
                    product_name = re.sub(r'^\(\d+\)\s*', '', servicio)
                    ba_product_id, ba_product_name_odoo = client.get_product_id(name_ilike=product_name, company_id=company_id)
                    if ba_product_id:
                        line_vals["product_id"] = ba_product_id
                        line_vals["name"] = ba_product_name_odoo
            if region == "and":
                def _and_populated(v):
                    s = str(v or "").strip().upper()
                    return bool(s) and s not in ("NO", "N/A", "N\\A")
                _rec   = _and_populated(request_data.get("honorarios_recupero"))
                _clm   = _and_populated(request_data.get("honorarios_claims_coordination"))
                _liab  = _and_populated(request_data.get("servicios_liability"))
                # If more than one field populated, fall back to recovery
                _case  = "recovery" if (_rec or (_rec + _clm + _liab) > 1) else ("claims" if _clm else ("liability" if _liab else "recovery"))
                if _case == "recovery":
                    _pid, _pname = client.get_product_id(name_ilike="Honorarios profesionales por gestión de recupero", company_id=company_id)
                    _analytic_name = "a. Legal Recovery AND"
                elif _case == "claims":
                    _pid, _pname = client.get_product_id(name_ilike="Honorarios profesionales por ajuste / liquidación de siniestro", company_id=company_id)
                    _analytic_name = "b. Claim Coordination AND"
                else:  # liability
                    _pid, _pname = client.get_product_id(name_ilike="Honorarios profesionales por gestión de siniestro", company_id=company_id)
                    _analytic_name = "b. Liability AND"
                if _pid:
                    line_vals["product_id"] = _pid
                    line_vals["name"] = _pname
                _and_analytic = client.get_analytic_account_id(name_ilike=_analytic_name, company_id=company_id)
                if _and_analytic:
                    line_vals["analytic_distribution"] = {str(_and_analytic): 100}
            if region == "df":
                _df_pid, _df_pname = client.get_product_id(name_ilike="Honorarios profesionales por gestión de recupero", company_id=company_id)
                if _df_pid:
                    line_vals["product_id"] = _df_pid
                    line_vals["name"] = _df_pname
                _df_analytic = client.get_analytic_account_id(name_ilike="[LR] a. Legal Recovery DF", company_id=company_id)
                if _df_analytic:
                    line_vals["analytic_distribution"] = {str(_df_analytic): 100}
            lines.append(line_vals)

        # --- Third-party expenses (TPE / Gastos de terceros) ---
        # When the request includes TPE info, append an additional invoice line
        # describing those expenses and (when available) charge the advance amount.
        tpe_narration_html = ""
        if str(request_data.get("incluye_gastos_terceros", "")).upper() == "SI" or request_data.get("cliente_tpe") or str(request_data.get("tpe", "")).upper() == "YES":
            tpe_fields = [
                ("Cliente (TPE)",          request_data.get("cliente_tpe")),
                ("Tipo de proceso",        request_data.get("tipo_proceso_tpe") or request_data.get("tipo_proceso")),
                ("Nuestra referencia",     request_data.get("nuestra_referencia_tpe")),
                ("Siniestro",              request_data.get("siniestro_tpe")),
                ("Póliza",                 request_data.get("poliza_tpe")),
                ("Proveedor del servicio", request_data.get("nombre_proveedor_tpe") or request_data.get("nombre_proveedor")),
                ("Monto del adelanto",     request_data.get("monto_adelanto")),
                ("Oponente",               request_data.get("nombre_oponente_tpe") or request_data.get("nombre_oponente")),
                ("Gasto a",                request_data.get("gasto_pagar_o_reintegrar")),
                ("Comentarios (TPE)",      request_data.get("comentarios_tpe")),
            ]
            tpe_rows = [(label, str(val).strip()) for label, val in tpe_fields
                        if val and str(val).strip() and str(val).strip().upper() != "N/A"]
            is_global_tpe = str(request_data.get("tpe", "")).upper() == "YES"
            if tpe_rows or is_global_tpe:
                # Multi-line description for the invoice line
                tpe_desc_lines = ["Gastos de terceros incluidos:"] + [f"  - {l}: {v}" for l, v in tpe_rows]
                # Parse advance/TPE amount — global uses 'tpe_amount', others use 'monto_adelanto'
                adv = 0.0
                for amt_field in ["monto_adelanto", "tpe_amount"]:
                    raw_adv = str(request_data.get(amt_field, "")).strip()
                    if raw_adv and raw_adv.upper() not in ("", "N/A"):
                        cleaned = re.sub(r'[^\d.,]', '', raw_adv)
                        if ',' in cleaned and '.' in cleaned:
                            if cleaned.rfind('.') > cleaned.rfind(','):
                                cleaned = cleaned.replace(',', '')
                            else:
                                cleaned = cleaned.replace('.', '').replace(',', '.')
                        elif ',' in cleaned:
                            cleaned = cleaned.replace(',', '.')
                        try:
                            adv = float(cleaned) if cleaned else 0.0
                        except ValueError:
                            adv = 0.0
                        if adv > 0:
                            break
                tpe_line = {
                    "name": "\n".join(tpe_desc_lines),
                    "quantity": 1,
                    "price_unit": adv,
                }
                # Use dedicated TPE account if configured for this region, else fall back to default
                tpe_line_account = tpe_account_id or account_id
                if tpe_line_account:
                    tpe_line["account_id"] = tpe_line_account
                if region == "global":
                    tpe_product_id, tpe_product_name_odoo = client.get_product_id(name_ilike="Gastos de Terceros", company_id=company_id)
                    if tpe_product_id:
                        tpe_line["product_id"] = tpe_product_id
                        tpe_line["name"] = tpe_product_name_odoo
                    tpe_analytic_id = client.get_analytic_account_id(name_ilike="10. TPE GLOBAL - UY", company_id=company_id)
                    if tpe_analytic_id:
                        tpe_line["analytic_distribution"] = {str(tpe_analytic_id): 100}
                lines.append(tpe_line)
                # Also build an HTML narration block for the invoice "Terms" tab
                rows_html = "".join(
                    f"<tr><td><b>{l}</b></td><td>{v}</td></tr>" for l, v in tpe_rows
                )
                tpe_narration_html = (
                    "<p><b>Gastos de terceros (third-party expenses)</b></p>"
                    f"<table>{rows_html}</table>"
                )

        if not lines:
            st.toast(f"⚠️ Odoo skip [{region.upper()}]: no billable amount found in request data", icon="⚠️")
            return None

        # --- Build references ---
        # Pick the first non-empty internal reference. scl_ref is checked before our_ref
        # because for SCL our_ref holds the siniestro (external), not the Barbuss ref.
        our_ref_str = next(
            (str(r).strip() for r in [
                request_data.get("scl_ref"),
                request_data.get("our_ref"),
                request_data.get("nuestra_referencia"),
                request_data.get("referencia_barbuss"),
            ] if r and str(r).strip() and str(r).strip() != "N/A"),
            ""
        )
        # your_ref → Y/ Reference (stored separately, not in ref)
        your_ref_val = request_data.get("your_ref")
        your_ref_str = str(your_ref_val).strip() if your_ref_val and your_ref_val != "N/A" else ""
        ref = our_ref_str if our_ref_str else f"Equali-{region.upper()}-{local_record_id}"

        # Custom Odoo fields (Studio + non-Studio variants exist; populate both to be safe)
        extra_vals = {}
        if our_ref_str:
            extra_vals["Our_reference"] = our_ref_str
            extra_vals["x_studio_our_reference"] = our_ref_str
        if your_ref_str:
            extra_vals["Y_reference"] = your_ref_str
            extra_vals["x_studio_y_reference"] = your_ref_str
        if tpe_narration_html:
            extra_vals["narration"] = tpe_narration_html

        invoice_date = request_data.get("request_date")
        if invoice_date == "N/A" or not invoice_date:
            invoice_date = None

        if region == "global" and invoice_date:
            try:
                due_date = (datetime.strptime(str(invoice_date), "%Y-%m-%d") + timedelta(days=60)).strftime("%Y-%m-%d")
                extra_vals["invoice_date_due"] = due_date
            except ValueError:
                pass

        st.toast(f"🔄 Odoo [{region.upper()}]: connecting to {client.url} / db={client.db}", icon="🔄")
        st.toast(f"🔄 Odoo [{region.upper()}]: creating invoice — partner={partner_id}, journal={journal_id}, company={company_id}, amount={amount}", icon="🔄")

        odoo_move_type = "out_refund" if is_credit_note else "out_invoice"

        # Set reversed_entry_id so Odoo links the credit note to the original invoice.
        # For GLOBAL this also drives l10n_co_edi_operation_type = "20" (non-stored computed field).
        if is_credit_note and region in ("global", "ba"):
            cancels_invoice = str(request_data.get("cancels_invoice", "")).strip()
            if cancels_invoice and cancels_invoice.upper() != "N/A":
                ctx_search = {"allowed_company_ids": [company_id]} if company_id else {}
                found_ids = client.execute_kw(
                    "account.move", "search",
                    [[["name", "=", cancels_invoice], ["company_id", "=", company_id]]],
                    {"limit": 1, "context": ctx_search},
                )
                if found_ids:
                    extra_vals["reversed_entry_id"] = found_ids[0]

        move_id = client.create_invoice(
            partner_id=partner_id,
            invoice_date=invoice_date,
            currency_id=currency_id,
            journal_id=journal_id,
            invoice_line_vals=lines,
            ref=ref,
            company_id=company_id,
            extra_vals=extra_vals,
            move_type=odoo_move_type,
        )

        st.toast(f"✅ Odoo [{region.upper()}]: draft invoice created — move_id={move_id}, ref={ref}", icon="✅")

        if move_id and region in ("global", "ba", "and") and is_credit_note:
            ctx = {"allowed_company_ids": [company_id]} if company_id else {}
            client.execute_kw("account.move", "write", [[move_id], {"l10n_co_edi_type": "91"}],
                              {"context": ctx} if ctx else None)
        if move_id and region == "global" and not is_credit_note:
            ctx = {"allowed_company_ids": [company_id]} if company_id else {}
            client.execute_kw("account.move", "write", [[move_id], {"l10n_co_edi_type": "2"}],
                              {"context": ctx} if ctx else None)
        if move_id and region == "and" and not is_credit_note:
            ctx = {"allowed_company_ids": [company_id]} if company_id else {}
            client.execute_kw("account.move", "write", [[move_id], {"l10n_co_edi_type": "1"}],
                              {"context": ctx} if ctx else None)

        if attachments:
            for filename, file_bytes in attachments:
                try:
                    client.attach_file(move_id, filename, file_bytes, company_id=company_id)
                except Exception as att_err:
                    st.toast(f"⚠️ Odoo [{region.upper()}]: attachment '{filename}' failed: {att_err}", icon="⚠️")

        return move_id

    except Exception as e:
        st.toast(f"❌ Odoo [{region.upper()}]: {e}", icon="❌")
        st.warning(f"Odoo invoice creation failed for {region.upper()}: {e}")
        return None


def _is_credit_note_service(val):
    """Return True if the service value represents a credit note (any language variant)."""
    s = str(val or "").upper()
    # Normalize Spanish accents for comparison
    for a, b in (("É","E"),("Á","A"),("Í","I"),("Ó","O"),("Ú","U"),("Ñ","N")):
        s = s.replace(a, b)
    return s in {"CREDIT NOTE", "NOTA DE CREDITO"}


def sync_odoo_payment_status(table_name, id_column="id", invoice_number_col="odoo_invoice_number", days=180,
                             credit_note_col=None, service_billed_col=None):
    """Sync payment status from Odoo for non-terminal records within the date window.

    Skips records already in terminal states (paid / reversed).
    Always includes in_payment records regardless of age.
    Reads matching move IDs in a single Odoo API call.
    Returns (updated, checked): records that changed and total records read from Odoo.

    If credit_note_col and service_billed_col are provided, records where
    service_billed_col = 'CREDIT NOTE' write the Odoo invoice name to credit_note_col
    instead of invoice_number_col.
    """
    _TERMINAL_STATES = ("paid", "reversed")

    client = get_odoo_client()
    if client is None:
        return 0, 0

    conn = get_connection()
    if not conn:
        return 0, 0

    updated = 0
    checked = 0
    use_credit_note_routing = credit_note_col and service_billed_col
    try:
        from datetime import timedelta as _td
        cutoff = datetime.now() - _td(days=days)
        cur = conn.cursor()
        extra_col = f", {service_billed_col}" if use_credit_note_routing else ""
        cur.execute(f"""
            SELECT {id_column}, odoo_move_id{extra_col}
            FROM {table_name}
            WHERE odoo_move_id IS NOT NULL
              AND (odoo_payment_state IS NULL
                   OR odoo_payment_state NOT IN %s)
              AND (created_at >= %s OR odoo_payment_state = 'in_payment')
        """, (_TERMINAL_STATES, cutoff))
        rows = cur.fetchall()

        if not rows:
            cur.close()
            return 0, 0

        # Map move_id -> (row_id, service_billed)
        move_id_to_row = {}
        for row in rows:
            row_id, move_id = row[0], row[1]
            service_val = row[2] if use_credit_note_routing else None
            move_id_to_row[move_id] = (row_id, service_val)
        move_ids = list(move_id_to_row.keys())

        # Single batch read from Odoo
        try:
            results = client.execute_kw(
                "account.move", "read",
                [move_ids],
                {"fields": ["name", "payment_state", "state"]},
            ) or []
        except Exception as e:
            st.error(f"Odoo batch read failed for {table_name}: {e}")
            cur.close()
            return 0, 0

        for invoice_data in results:
            move_id = invoice_data.get("id")
            row_info = move_id_to_row.get(move_id)
            if row_info is None:
                continue

            row_id, service_val = row_info
            checked += 1
            payment_state = invoice_data.get("payment_state", "not_paid")
            odoo_state = invoice_data.get("state", "draft")
            raw_name = invoice_data.get("name", "") or ""
            invoice_number = raw_name if (odoo_state == "posted" and raw_name not in ("", "/")) else None

            is_credit_note_record = use_credit_note_routing and _is_credit_note_service(service_val)
            target_col = credit_note_col if is_credit_note_record else invoice_number_col

            cur.execute(f"""
                UPDATE {table_name}
                SET odoo_payment_state = %s,
                    {target_col} = COALESCE(%s, {target_col})
                WHERE {id_column} = %s
                  AND (odoo_payment_state IS DISTINCT FROM %s
                       OR ({target_col} IS DISTINCT FROM %s AND %s IS NOT NULL))
            """, (payment_state, invoice_number, row_id,
                  payment_state, invoice_number, invoice_number))
            if cur.rowcount > 0:
                updated += 1

        conn.commit()
        cur.close()
    except Exception as e:
        st.error(f"Odoo sync error on {table_name}: {e}")
    finally:
        release_connection(conn)

    return updated, checked


def ensure_odoo_columns():
    """Add odoo_move_id and odoo_payment_state columns to all invoice tables if they don't exist."""
    tables = [
        "invoice_requests",
        "scl_invoice_requests",
        "anr_invoice_requests",
        "df_invoice_requests",
        "ba_invoice_requests",
        "liq_invoice_requests",
        "suite_invoice_requests",
    ]
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            for table in tables:
                for col_def in ["odoo_move_id INTEGER", "odoo_payment_state VARCHAR(50)", "odoo_invoice_number VARCHAR(100)"]:
                    cur.execute(f"""
                        DO $$ BEGIN
                            ALTER TABLE {table} ADD COLUMN {col_def};
                        EXCEPTION
                            WHEN duplicate_column THEN NULL;
                            WHEN undefined_table  THEN NULL;
                        END $$;
                    """)
            # Migrate invoice_requests.invoice_number to VARCHAR so it can hold Odoo invoice names
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE invoice_requests ALTER COLUMN invoice_number TYPE VARCHAR(100) USING invoice_number::VARCHAR;
                EXCEPTION WHEN undefined_column THEN NULL;
                END $$;
            """)
            # Migrate ba_invoice_requests.factura to VARCHAR so it can hold Odoo invoice names
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE ba_invoice_requests ALTER COLUMN factura TYPE VARCHAR(100) USING factura::VARCHAR;
                EXCEPTION WHEN undefined_column THEN NULL;
                END $$;
            """)
            # Migrate scl_invoice_requests.factura to VARCHAR so it can hold Odoo invoice names
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE scl_invoice_requests ALTER COLUMN factura TYPE VARCHAR(100) USING factura::VARCHAR;
                EXCEPTION WHEN undefined_column THEN NULL;
                END $$;
            """)
            # Migrate nota_de_credito to TEXT on all tables so it can hold Odoo credit note names
            for _tbl in ["scl_invoice_requests", "anr_invoice_requests", "df_invoice_requests",
                         "ba_invoice_requests", "liq_invoice_requests"]:
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE {_tbl} ALTER COLUMN nota_de_credito TYPE TEXT USING nota_de_credito::TEXT;
                    EXCEPTION WHEN undefined_column THEN NULL;
                    END $$;
                """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.warning(f"Odoo column migration warning: {e}")
        finally:
            release_connection(conn)

# =============================================================================
# 2. AUTHENTICATION & IDENTITY
# =============================================================================

DEV_MODE = os.getenv("DEV_MODE", "false").lower() == "true"

if DEV_MODE:
    is_logged_in = True
    current_user = os.getenv("DEV_USER_EMAIL", "dev@barbuss.com")
    user_email = current_user
else:
    try:
        user_info = st.user
        current_user = None
        
        # Try to get email from st.user
        if hasattr(st.user, "email") and st.user.email:
            current_user = st.user.email
        elif isinstance(user_info, dict) and user_info.get("email"):
            current_user = user_info.get("email")
        elif hasattr(st, "experimental_user") and st.experimental_user.get("email"):
            current_user = st.experimental_user.get("email")
        
        is_logged_in = current_user is not None and current_user != ""
        
        if not current_user:
            current_user = "Local/Dev User"
            
    except Exception as e:
        is_logged_in = False
        current_user = "Local/Dev User"

    if not is_logged_in:
        st.image("https://i.postimg.cc/fLZ6Kg80/logo-removebg-preview.png", width=300)
        st.title("Welcome to Equali")
        st.info("Please sign in with your company account to continue.")
        if st.button("Log in with Microsoft", use_container_width=True):
            st.login("microsoft")
        st.stop()

    # Domain Authorization Check
    user_email = st.user.get("email", "")
    if not user_email.lower().endswith("@barbuss.com"):
        st.error(f"Access Denied. The email {user_email} is not authorized.")
        st.warning("This tool is restricted to @barbuss.com accounts only.")
        if st.button("Log out"):
            st.logout()
        st.stop()

logo_url = "https://i.postimg.cc/fLZ6Kg80/logo-removebg-preview.png"
logo_width = 400
if st.session_state.get("hist_search_v_strict", "").strip().lower() == "tuki":
    logo_url = "https://i.postimg.cc/tgdQQvYJ/tuki-mode.png"
    logo_width = 500  # Taller to avoid cropping

st.image(logo_url, width=logo_width)
st.markdown("""
    <style>
        [data-testid="stImage"] { margin-bottom: -30px; }
        [data-testid="block-container"] { padding-top: 0rem !important; }
        div.block-container { padding-top: 30px !important; }
    </style>
""", unsafe_allow_html=True)

# =============================================================================
# 4. DATABASE CONNECTION & PERFORMANCE
# =============================================================================

# Initialize connection pool
connection_pool = None

def init_connection_pool():
    """Initialize the database connection pool."""
    global connection_pool
    if connection_pool is None:
        try:
            connection_pool = psycopg2.pool.ThreadedConnectionPool(
                2, 25,  # min/max connections
                dbname=os.getenv("DB_NAME"),
                user=os.getenv("DB_USER"),
                password=os.getenv("DB_PASSWORD"),
                host=os.getenv("DB_HOST"),
                port=os.getenv("DB_PORT"),
                client_encoding='utf8'
            )
        except Exception as e:
            st.error(f"Connection Pool Error: {e}")

def get_connection():
    """Get a connection from the pool."""
    global connection_pool
    if connection_pool is None:
        init_connection_pool()
    try:
        return connection_pool.getconn()
    except Exception as e:
        st.error(f"Connection Error: {e}")
        return None

def release_connection(conn):
    """Release a connection back to the pool."""
    global connection_pool
    if conn and connection_pool:
        connection_pool.putconn(conn)

def get_pending_transfers(bank_filter=None):
    """Get pending transfers with optimized query."""
    conn = get_connection()
    try:
        query = """
            SELECT id, date_received, client_name, amount, currency, 
                   barbuss_reference, transaction_type, receipt_number, 
                   comments, bank, tpe_ba, factura, concepto, concepto_2 
            FROM incoming_transfers 
            WHERE (status='pending' OR status IS NULL)
        """
        if bank_filter and bank_filter != "All Banks":
            query += f" AND LOWER(bank) = LOWER('{bank_filter}')"
        query += " ORDER BY date_received DESC, id DESC"
        
        df = pd.read_sql(query, conn)
        
        df['date_received'] = pd.to_datetime(df['date_received'])
        df['aging'] = (pd.Timestamp.now().normalize() - df['date_received']).dt.days
        return df
    finally:
        release_connection(conn)

INVOICE_SEARCH_FIELDS = {
    "All Fields":      None,
    "Our Reference":   "our_ref",
    "Created By":      "request_user",
    "Send Invoice To": "send_invoice_to",
    "Service Billed":  "service_billed",
    "Recovery Group":  "recovery_group",
    "Invoice To":      "invoice_to_name",
    "Assured":         "assured_name",
}

def search_invoice_requests(search_query, search_field=None):
    """Search invoice requests with SQL-level filtering for better performance."""
    conn = get_connection()
    try:
        att_subquery = """
            LEFT JOIN (
                SELECT invoice_request_id,
                       COUNT(*) AS attachment_count,
                       STRING_AGG('- ' || attachment_number::text || ': ' || attachment_name, chr(10) ORDER BY attachment_number) AS attachment_list
                FROM invoice_attachments
                GROUP BY invoice_request_id
            ) _att ON ir.id = _att.invoice_request_id
        """
        if search_query:
            if search_field and search_field in INVOICE_SEARCH_FIELDS.values():
                query = f"""
                    SELECT ir.*, COALESCE(_att.attachment_count, 0) AS attachment_count, _att.attachment_list
                    FROM invoice_requests ir
                    {att_subquery}
                    WHERE ir.{search_field} ILIKE %s
                    ORDER BY ir.request_date DESC NULLS LAST, ir.created_at DESC
                """
                params = (f"%{search_query}%",)
            else:
                query = f"""
                    SELECT ir.*, COALESCE(_att.attachment_count, 0) AS attachment_count, _att.attachment_list
                    FROM invoice_requests ir
                    {att_subquery}
                    WHERE ir.invoice_to_name ILIKE %s 
                       OR ir.our_ref ILIKE %s 
                       OR ir.your_ref ILIKE %s
                       OR ir.assured_name ILIKE %s
                    ORDER BY ir.request_date DESC NULLS LAST, ir.created_at DESC
                """
                params = (f"%{search_query}%", f"%{search_query}%", f"%{search_query}%", f"%{search_query}%")
            df = pd.read_sql(query, conn, params=params)
        else:
            query = f"""
                SELECT ir.*, COALESCE(_att.attachment_count, 0) AS attachment_count, _att.attachment_list
                FROM invoice_requests ir
                {att_subquery}
                ORDER BY ir.request_date DESC NULLS LAST, ir.created_at DESC
            """
            df = pd.read_sql(query, conn)

        if not df.empty:
            df['request_date'] = pd.to_datetime(df['request_date'], errors='coerce')
            df['request_date'] = df['request_date'].dt.date

            cols = df.columns.tolist()
            if 'invoiced_amount' in cols and 'invoice_number' in cols:
                cols.remove('invoiced_amount')
                inv_num_idx = cols.index('invoice_number')
                cols.insert(inv_num_idx, 'invoiced_amount')
                df = df[cols]

        return df
    finally:
        release_connection(conn)

def ensure_scl_tables():
    """Create SCL-specific tables if they don't exist."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS scl_invoice_requests (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    fecha DATE,
                    tipo_documento VARCHAR(255),
                    cliente VARCHAR(255),
                    contacto_email VARCHAR(500),
                    numero_siniestro VARCHAR(255),
                    scl_ref VARCHAR(255),
                    monto_recuperado NUMERIC(15, 2),
                    moneda VARCHAR(10),
                    gastos_terceros NUMERIC(15, 2)
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS scl_invoice_attachments (
                    id SERIAL PRIMARY KEY,
                    scl_invoice_request_id INTEGER REFERENCES scl_invoice_requests(id),
                    attachment_number INTEGER,
                    attachment_name VARCHAR(500),
                    attachment_data BYTEA,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Add new columns if they don't exist yet
            for col_def in [
                "factura INTEGER",
                "nota_de_credito INTEGER",
                "comments TEXT",
                "entro_el_recupero TEXT",
            ]:
                col_name = col_def.split()[0]
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE scl_invoice_requests ADD COLUMN {col_def};
                    EXCEPTION WHEN duplicate_column THEN NULL;
                    END $$;
                """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"SCL Table Init Error: {e}")
        finally:
            release_connection(conn)

def search_scl_invoice_requests(search_query=None):
    """Search SCL invoice requests."""
    conn = get_connection()
    try:
        if search_query:
            query = """
                SELECT s.id, s.created_at, s.request_user, s.fecha, s.tipo_documento,
                       s.cliente, s.contacto_email, s.numero_siniestro, s.scl_ref,
                       s.monto_recuperado, s.moneda, s.gastos_terceros,
                       s.factura, s.nota_de_credito, s.comments,
                       s.entro_el_recupero, s.odoo_invoice_number,
                       COALESCE(a.attachment_count, 0) AS attachment_count
                FROM scl_invoice_requests s
                LEFT JOIN (
                    SELECT scl_invoice_request_id, COUNT(*) AS attachment_count
                    FROM scl_invoice_attachments
                    GROUP BY scl_invoice_request_id
                ) a ON s.id = a.scl_invoice_request_id
                WHERE s.cliente ILIKE %s
                   OR s.numero_siniestro ILIKE %s
                   OR s.scl_ref ILIKE %s
                   OR s.request_user ILIKE %s
                ORDER BY s.fecha DESC NULLS LAST, s.created_at DESC
            """
            params = tuple(f"%{search_query}%" for _ in range(4))
            df = pd.read_sql(query, conn, params=params)
        else:
            query = """
                SELECT s.id, s.created_at, s.request_user, s.fecha, s.tipo_documento,
                       s.cliente, s.contacto_email, s.numero_siniestro, s.scl_ref,
                       s.monto_recuperado, s.moneda, s.gastos_terceros,
                       s.factura, s.nota_de_credito, s.comments,
                       s.entro_el_recupero, s.odoo_invoice_number,
                       COALESCE(a.attachment_count, 0) AS attachment_count
                FROM scl_invoice_requests s
                LEFT JOIN (
                    SELECT scl_invoice_request_id, COUNT(*) AS attachment_count
                    FROM scl_invoice_attachments
                    GROUP BY scl_invoice_request_id
                ) a ON s.id = a.scl_invoice_request_id
                ORDER BY s.fecha DESC NULLS LAST, s.created_at DESC
            """
            df = pd.read_sql(query, conn)
        if not df.empty:
            df['fecha'] = pd.to_datetime(df['fecha'], errors='coerce').dt.date
        return df
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_scl_tables()
            return pd.DataFrame()
        st.error(f"SCL Search Error: {e}")
        return pd.DataFrame()
    finally:
        release_connection(conn)

def ensure_anr_tables():
    """Create ANR-specific tables if they don't exist."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS anr_invoice_requests (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    tipo_solicitud VARCHAR(50),
                    cliente TEXT,
                    nuestra_referencia TEXT,
                    referencia_cliente TEXT,
                    oponente TEXT,
                    honorarios_recupero TEXT,
                    honorarios_claims_coordination TEXT,
                    servicios_liability TEXT,
                    observaciones TEXT,
                    incluye_gastos_terceros VARCHAR(10),
                    cliente_tpe TEXT,
                    nuestra_referencia_tpe TEXT,
                    referencia_cliente_tpe TEXT,
                    tipo_proceso TEXT,
                    nombre_proveedor TEXT,
                    monto_adelanto TEXT,
                    nombre_oponente TEXT,
                    gasto_pagar_o_reintegrar TEXT,
                    comentarios_adicionales TEXT,
                    factura INTEGER,
                    nota_de_credito INTEGER,
                    comments TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS anr_invoice_attachments (
                    id SERIAL PRIMARY KEY,
                    anr_invoice_request_id INTEGER REFERENCES anr_invoice_requests(id),
                    attachment_number INTEGER,
                    attachment_name VARCHAR(500),
                    attachment_data BYTEA,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Add new _tpe columns if they don't exist yet
            for col_def in [
                "cliente_tpe TEXT",
                "nuestra_referencia_tpe TEXT",
                "referencia_cliente_tpe TEXT",
            ]:
                col_name = col_def.split()[0]
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE anr_invoice_requests ADD COLUMN {col_def};
                    EXCEPTION WHEN duplicate_column THEN NULL;
                    END $$;
                """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"ANR Table Init Error: {e}")
        finally:
            release_connection(conn)

def search_anr_invoice_requests(search_query=None):
    """Search ANR invoice requests."""
    conn = get_connection()
    try:
        cols = """s.id, s.created_at, s.request_user, s.tipo_solicitud,
                  s.cliente, s.nuestra_referencia, s.referencia_cliente,
                  s.oponente, s.honorarios_recupero, s.honorarios_claims_coordination,
                  s.servicios_liability, s.observaciones, s.incluye_gastos_terceros,
                  s.cliente_tpe, s.nuestra_referencia_tpe, s.referencia_cliente_tpe,
                  s.tipo_proceso, s.nombre_proveedor, s.monto_adelanto,
                  s.nombre_oponente, s.gasto_pagar_o_reintegrar, s.comentarios_adicionales,
                  s.factura, s.nota_de_credito, s.comments,
                  s.odoo_invoice_number,
                  COALESCE(a.attachment_count, 0) AS attachment_count"""
        join = """FROM anr_invoice_requests s
                  LEFT JOIN (
                      SELECT anr_invoice_request_id, COUNT(*) AS attachment_count
                      FROM anr_invoice_attachments
                      GROUP BY anr_invoice_request_id
                  ) a ON s.id = a.anr_invoice_request_id"""
        if search_query:
            query = f"""
                SELECT {cols}
                {join}
                WHERE s.cliente ILIKE %s
                   OR s.nuestra_referencia ILIKE %s
                   OR s.referencia_cliente ILIKE %s
                   OR s.request_user ILIKE %s
                   OR s.oponente ILIKE %s
                   OR s.nombre_oponente ILIKE %s
                   OR s.cliente_tpe ILIKE %s
                   OR s.nuestra_referencia_tpe ILIKE %s
                ORDER BY s.created_at DESC
            """
            params = tuple(f"%{search_query}%" for _ in range(8))
            df = pd.read_sql(query, conn, params=params)
        else:
            query = f"""
                SELECT {cols}
                {join}
                ORDER BY s.created_at DESC
            """
            df = pd.read_sql(query, conn)
        return df
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_anr_tables()
            return pd.DataFrame()
        st.error(f"ANR Search Error: {e}")
        return pd.DataFrame()
    finally:
        release_connection(conn)

def ensure_df_tables():
    """Create DF invoice tables if they don't exist."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS df_invoice_requests (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    tipo_solicitud VARCHAR(50),
                    cliente TEXT,
                    tipo_caso TEXT,
                    si_eligio_otro TEXT,
                    nuestra_referencia TEXT,
                    siniestro TEXT,
                    poliza TEXT,
                    recupero TEXT,
                    oponente TEXT,
                    fecha_pago DATE,
                    incluye_gastos_terceros VARCHAR(10),
                    cliente_tpe TEXT,
                    tipo_proceso TEXT,
                    nuestra_referencia_tpe TEXT,
                    siniestro_tpe TEXT,
                    poliza_tpe TEXT,
                    nombre_proveedor TEXT,
                    monto_adelanto TEXT,
                    nombre_oponente TEXT,
                    gasto_pagar_o_reintegrar TEXT,
                    comentarios_tpe TEXT,
                    factura INTEGER,
                    nota_de_credito INTEGER,
                    comments TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS df_invoice_attachments (
                    id SERIAL PRIMARY KEY,
                    df_invoice_request_id INTEGER REFERENCES df_invoice_requests(id),
                    attachment_number INTEGER,
                    attachment_name VARCHAR(500),
                    attachment_data BYTEA,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"DF Table Init Error: {e}")
        finally:
            release_connection(conn)

def search_df_invoice_requests(search_query=None):
    """Search DF invoice requests."""
    conn = get_connection()
    try:
        cols = """s.id, s.created_at, s.request_user, s.tipo_solicitud,
                  s.cliente, s.tipo_caso, s.si_eligio_otro,
                  s.nuestra_referencia, s.siniestro, s.poliza,
                  s.recupero, s.oponente, s.fecha_pago, s.incluye_gastos_terceros,
                  s.cliente_tpe, s.tipo_proceso, s.nuestra_referencia_tpe,
                  s.siniestro_tpe, s.poliza_tpe, s.nombre_proveedor,
                  s.monto_adelanto, s.nombre_oponente, s.gasto_pagar_o_reintegrar,
                  s.comentarios_tpe,
                  s.factura, s.nota_de_credito, s.comments,
                  s.odoo_invoice_number,
                  COALESCE(a.attachment_count, 0) AS attachment_count"""
        join = """FROM df_invoice_requests s
                  LEFT JOIN (
                      SELECT df_invoice_request_id, COUNT(*) AS attachment_count
                      FROM df_invoice_attachments
                      GROUP BY df_invoice_request_id
                  ) a ON s.id = a.df_invoice_request_id"""
        if search_query:
            query = f"""
                SELECT {cols}
                {join}
                WHERE s.cliente ILIKE %s
                   OR s.nuestra_referencia ILIKE %s
                   OR s.siniestro ILIKE %s
                   OR s.request_user ILIKE %s
                   OR s.oponente ILIKE %s
                   OR s.nombre_oponente ILIKE %s
                   OR s.cliente_tpe ILIKE %s
                   OR s.nuestra_referencia_tpe ILIKE %s
                ORDER BY s.created_at DESC
            """
            params = tuple(f"%{search_query}%" for _ in range(8))
            df = pd.read_sql(query, conn, params=params)
        else:
            query = f"""
                SELECT {cols}
                {join}
                ORDER BY s.created_at DESC
            """
            df = pd.read_sql(query, conn)
        return df
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_df_tables()
            return pd.DataFrame()
        st.error(f"DF Search Error: {e}")
        return pd.DataFrame()
    finally:
        release_connection(conn)

def ensure_ba_tables():
    """Create BA invoice tables if they don't exist."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ba_invoice_requests (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    tipo_pedido VARCHAR(50),
                    cliente_cuit TEXT,
                    referencia_barbuss TEXT,
                    referencia_cliente TEXT,
                    servicio_facturar TEXT,
                    monto_recuperado_ars TEXT,
                    monto_facturar TEXT,
                    monto_gastos TEXT,
                    caso_factura_anular TEXT,
                    factura INTEGER,
                    nota_de_credito INTEGER,
                    comments TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ba_invoice_attachments (
                    id SERIAL PRIMARY KEY,
                    ba_invoice_request_id INTEGER REFERENCES ba_invoice_requests(id),
                    attachment_number INTEGER,
                    attachment_name VARCHAR(500),
                    attachment_data BYTEA,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            for _col in ["credit_note_reason TEXT"]:
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE ba_invoice_requests ADD COLUMN {_col};
                    EXCEPTION WHEN duplicate_column THEN NULL;
                    END $$;
                """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"BA Table Init Error: {e}")
        finally:
            release_connection(conn)

def search_ba_invoice_requests(search_query=None):
    """Search BA invoice requests."""
    conn = get_connection()
    try:
        cols = """s.id, s.created_at, s.request_user, s.tipo_pedido,
                  s.cliente_cuit, s.referencia_barbuss, s.referencia_cliente,
                  s.servicio_facturar, s.monto_recuperado_ars, s.monto_facturar,
                  s.monto_gastos, s.caso_factura_anular,
                  s.factura, s.nota_de_credito, s.comments,
                  s.odoo_invoice_number,
                  COALESCE(a.attachment_count, 0) AS attachment_count"""
        join = """FROM ba_invoice_requests s
                  LEFT JOIN (
                      SELECT ba_invoice_request_id, COUNT(*) AS attachment_count
                      FROM ba_invoice_attachments
                      GROUP BY ba_invoice_request_id
                  ) a ON s.id = a.ba_invoice_request_id"""
        if search_query:
            query = f"""
                SELECT {cols}
                {join}
                WHERE s.cliente_cuit ILIKE %s
                   OR s.referencia_barbuss ILIKE %s
                   OR s.referencia_cliente ILIKE %s
                   OR s.request_user ILIKE %s
                   OR s.servicio_facturar ILIKE %s
                ORDER BY s.created_at DESC
            """
            params = tuple(f"%{search_query}%" for _ in range(5))
            df = pd.read_sql(query, conn, params=params)
        else:
            query = f"""
                SELECT {cols}
                {join}
                ORDER BY s.created_at DESC
            """
            df = pd.read_sql(query, conn)
        return df
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_ba_tables()
            return pd.DataFrame()
        st.error(f"BA Search Error: {e}")
        return pd.DataFrame()
    finally:
        release_connection(conn)

def ensure_liquidadores_tables():
    """Create LIQUIDADORES-specific tables if they don't exist."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS liq_invoice_requests (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    email VARCHAR(500),
                    fecha DATE,
                    tipo_documento VARCHAR(255),
                    factura_que_anula VARCHAR(255),
                    nombre_solicitante VARCHAR(255),
                    cliente VARCHAR(500),
                    scl_ref VARCHAR(255),
                    numero_siniestro VARCHAR(255),
                    numero_poliza VARCHAR(255),
                    contacto_cia_seguros VARCHAR(500),
                    monto_honorarios_uf NUMERIC(15, 4),
                    valor_uf NUMERIC(15, 4),
                    monto_clp NUMERIC(15, 2),
                    factura INTEGER,
                    nota_de_credito INTEGER,
                    comments TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS liq_invoice_attachments (
                    id SERIAL PRIMARY KEY,
                    liq_invoice_request_id INTEGER REFERENCES liq_invoice_requests(id),
                    attachment_number INTEGER,
                    attachment_name VARCHAR(500),
                    attachment_data BYTEA,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"LIQUIDADORES Table Init Error: {e}")
        finally:
            release_connection(conn)

def search_liquidadores_invoice_requests(search_query=None):
    """Search LIQUIDADORES invoice requests."""
    conn = get_connection()
    try:
        cols = """s.id, s.created_at, s.request_user, s.email, s.fecha,
                  s.tipo_documento, s.factura_que_anula, s.nombre_solicitante,
                  s.cliente, s.scl_ref, s.numero_siniestro, s.numero_poliza,
                  s.contacto_cia_seguros, s.monto_honorarios_uf, s.valor_uf,
                  s.monto_clp,
                  s.factura, s.nota_de_credito, s.comments,
                  s.odoo_invoice_number,
                  COALESCE(a.attachment_count, 0) AS attachment_count"""
        join = """FROM liq_invoice_requests s
                  LEFT JOIN (
                      SELECT liq_invoice_request_id, COUNT(*) AS attachment_count
                      FROM liq_invoice_attachments
                      GROUP BY liq_invoice_request_id
                  ) a ON s.id = a.liq_invoice_request_id"""
        if search_query:
            query = f"""
                SELECT {cols}
                {join}
                WHERE s.cliente ILIKE %s
                   OR s.numero_siniestro ILIKE %s
                   OR s.scl_ref ILIKE %s
                   OR s.request_user ILIKE %s
                   OR s.nombre_solicitante ILIKE %s
                   OR s.numero_poliza ILIKE %s
                ORDER BY s.fecha DESC NULLS LAST, s.created_at DESC
            """
            params = tuple(f"%{search_query}%" for _ in range(6))
            df = pd.read_sql(query, conn, params=params)
        else:
            query = f"""
                SELECT {cols}
                {join}
                ORDER BY s.fecha DESC NULLS LAST, s.created_at DESC
            """
            df = pd.read_sql(query, conn)
        if not df.empty:
            df['fecha'] = pd.to_datetime(df['fecha'], errors='coerce').dt.date
        return df
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_liquidadores_tables()
            return pd.DataFrame()
        st.error(f"LIQUIDADORES Search Error: {e}")
        return pd.DataFrame()
    finally:
        release_connection(conn)

def ensure_suite_tables():
    """Create Suite-specific tables if they don't exist."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS suite_invoice_requests (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    request_date DATE,
                    our_ref TEXT,
                    your_ref TEXT,
                    client TEXT,
                    send_invoice_to TEXT,
                    recovery_group TEXT,
                    service_type TEXT,
                    currency VARCHAR(20),
                    recovered_amount NUMERIC(15,2),
                    received_amount NUMERIC(15,2),
                    received_on DATE,
                    credited_in TEXT,
                    barbuss_fees NUMERIC(15,2),
                    assured TEXT,
                    payer TEXT,
                    transfer_to TEXT,
                    specify_conditions TEXT,
                    comments TEXT,
                    factura INTEGER,
                    nota_de_credito TEXT,
                    odoo_move_id INTEGER,
                    odoo_payment_state VARCHAR(50)
                )
            """)
            for _col_def in ["odoo_move_id INTEGER", "odoo_payment_state VARCHAR(50)", "odoo_invoice_number VARCHAR(100)"]:
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE suite_invoice_requests ADD COLUMN {_col_def};
                    EXCEPTION WHEN duplicate_column THEN NULL;
                    END $$;
                """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS suite_invoice_attachments (
                    id SERIAL PRIMARY KEY,
                    suite_invoice_request_id INTEGER REFERENCES suite_invoice_requests(id),
                    attachment_number INTEGER,
                    attachment_name VARCHAR(500),
                    attachment_data BYTEA,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"Suite Table Init Error: {e}")
        finally:
            release_connection(conn)

def ensure_suite_lander_table():
    """Create suite_lander staging table (populated by the Suite CRM API)."""
    conn = get_connection()
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS suite_lander (
                    id SERIAL PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    request_user VARCHAR(255),
                    request_date DATE,
                    our_ref TEXT,
                    your_ref TEXT,
                    client TEXT,
                    send_invoice_to TEXT,
                    recovery_group TEXT,
                    service_type TEXT,
                    currency VARCHAR(20),
                    recovered_amount NUMERIC(15,2),
                    received_amount NUMERIC(15,2),
                    received_on DATE,
                    credited_in TEXT,
                    barbuss_fees NUMERIC(15,2),
                    assured TEXT,
                    payer TEXT,
                    transfer_to TEXT,
                    specify_conditions TEXT,
                    comments TEXT,
                    factura INTEGER,
                    nota_de_credito TEXT,
                    odoo_move_id INTEGER,
                    odoo_payment_state VARCHAR(50)
                )
            """)
            conn.commit()
            cur.close()
        except Exception as e:
            st.error(f"Suite Lander Table Init Error: {e}")
        finally:
            release_connection(conn)

def fetch_suite_lander_data(our_ref):
    """Return the most recent suite_lander row matching the given our_ref, or None."""
    conn = get_connection()
    if not conn:
        return None
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT request_user, request_date, our_ref, your_ref, client,
                   send_invoice_to, recovery_group, service_type, currency,
                   recovered_amount, received_amount, received_on, credited_in,
                   barbuss_fees, assured, payer, transfer_to,
                   specify_conditions, comments
            FROM suite_lander
            WHERE our_ref ILIKE %s
            ORDER BY updated_at DESC, created_at DESC
            LIMIT 1
        """, (our_ref.strip(),))
        cols = [d[0] for d in cur.description]
        row = cur.fetchone()
        cur.close()
        return dict(zip(cols, row)) if row else None
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_suite_lander_table()
        else:
            st.error(f"Suite Lander Fetch Error: {e}")
        return None
    finally:
        release_connection(conn)

def search_suite_invoice_requests(search_query=None):
    """Search Suite invoice requests."""
    conn = get_connection()
    try:
        cols = """s.id, s.created_at, s.request_user, s.request_date,
                  s.our_ref, s.your_ref, s.client, s.send_invoice_to,
                  s.recovery_group, s.service_type, s.currency,
                  s.recovered_amount, s.received_amount, s.received_on,
                  s.credited_in, s.barbuss_fees, s.assured, s.payer,
                  s.transfer_to, s.specify_conditions, s.comments,
                  s.factura, s.nota_de_credito,
                  s.odoo_invoice_number,
                  COALESCE(a.attachment_count, 0) AS attachment_count"""
        join = """FROM suite_invoice_requests s
                  LEFT JOIN (
                      SELECT suite_invoice_request_id, COUNT(*) AS attachment_count
                      FROM suite_invoice_attachments
                      GROUP BY suite_invoice_request_id
                  ) a ON s.id = a.suite_invoice_request_id"""
        if search_query:
            query = f"""
                SELECT {cols}
                {join}
                WHERE s.our_ref ILIKE %s
                   OR s.your_ref ILIKE %s
                   OR s.client ILIKE %s
                   OR s.request_user ILIKE %s
                   OR s.assured ILIKE %s
                   OR s.payer ILIKE %s
                   OR s.recovery_group ILIKE %s
                ORDER BY s.created_at DESC
            """
            params = tuple(f"%{search_query}%" for _ in range(7))
            df = pd.read_sql(query, conn, params=params)
        else:
            query = f"SELECT {cols} {join} ORDER BY s.created_at DESC"
            df = pd.read_sql(query, conn)
        return df
    except Exception as e:
        if "does not exist" in str(e).lower():
            ensure_suite_tables()
            return pd.DataFrame()
        st.error(f"Suite Search Error: {e}")
        return pd.DataFrame()
    finally:
        release_connection(conn)

def clean_numeric(value):
    if value is None or pd.isna(value):
        return 0.0
    val_str = re.sub(r'[^\d,.-]', '', str(value))
    if '.' in val_str and ',' in val_str:
        if val_str.rfind(',') > val_str.rfind('.'):
            val_str = val_str.replace('.', '').replace(',', '.')
        else:
            val_str = val_str.replace(',', '')
    elif ',' in val_str:
        val_str = val_str.replace(',', '.')
    try:
        return float(val_str)
    except ValueError:
        return 0.0

def find_ref(description):
    if not description:
        return None
    description = str(description).upper()
    unidades = ['SCL', 'BR', 'AND', 'ANR', 'ROT', 'AF', 'DF', 'US', 'BA', 'HAM', 'SAR', 'LON', 'PAR', 'MIL', 'MAD', 'NA', 'SP']
    prefix_pattern = '|'.join(unidades)
    clean_text = re.sub(r'\s*-\s*', '-', description)
    pattern = rf'\b({prefix_pattern})-(\d{{6}})(?:-([A-Z]+))?\b'
    match = re.search(pattern, clean_text)
    if match:
        prefix = match.group(1)
        number = match.group(2)
        suffix = match.group(3)
        return f"{prefix}-{number}-{suffix}" if suffix else f"{prefix}-{number}"
    return None

def log_audit(table, column, record_id, old_val, new_val):
    import numpy as np

    def clean_val(v):
        if isinstance(v, (np.int64, np.int32)):
            return str(int(v))
        if isinstance(v, (np.float64, np.float32)):
            return str(float(v))
        return str(v).strip() if v is not None else ""

    s_old = clean_val(old_val)
    s_new = clean_val(new_val)
    if s_old == s_new:
        return

    conn = get_connection()
    if conn:
        try:
            conn.set_session(autocommit=True)
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO audit_logs (user_name, table_name, column_name, record_id, old_value, new_value)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (current_user, table, column, int(record_id), s_old, s_new))
            st.toast(f"Change by {current_user} saved", icon="📝")
        except Exception as e:
            st.error(f"Audit Log Database Error: {e}")
        finally:
            release_connection(conn)

def get_user_role(email):
    conn = get_connection()
    role = "USER"
    if conn:
        try:
            cur = conn.cursor()
            cur.execute("SELECT role FROM user_permissions WHERE email = %s", (email,))
            result = cur.fetchone()
            if result:
                role = result[0]
        except Exception as e:
            print(f"Error fetching role: {e}")
        finally:
            release_connection(conn)
    return role

def get_bank_last_updated(bank_name):
    """Get the last updated timestamp for a specific bank."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT last_updated FROM bank_updates WHERE bank = %s", (bank_name,))
        result = cur.fetchone()
        cur.close()
        if result:
            return result[0]
        return None
    except Exception as e:
        return None
    finally:
        release_connection(conn)

def update_bank_timestamp(bank_name):
    """Update or insert the timestamp for a bank."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO bank_updates (bank, last_updated) 
            VALUES (%s, NOW()) 
            ON CONFLICT (bank) 
            DO UPDATE SET last_updated = NOW()
        """, (bank_name,))
        conn.commit()
        cur.close()
        return True
    except Exception as e:
        st.error(f"Error updating bank timestamp: {e}")
        return False
    finally:
        release_connection(conn)

def get_recovery_payment_data():
    """Get recovery transfers with matched invoice data."""
    conn = get_connection()
    try:
        query = """
            SELECT 
                it.id,
                it.date_received,
                it.client_name,
                it.amount,
                it.barbuss_reference,
                it.bank,
                ir.invoice_number,
                ir.invoice_to_name,
                ir.send_invoice_to,
                ir.transfer_to_account,
                ir.recovered_amount,
                ir.received_amount,
                ir.invoiced_amount
            FROM incoming_transfers it
            LEFT JOIN invoice_requests ir 
                ON UPPER(TRIM(it.barbuss_reference)) = UPPER(TRIM(ir.our_ref))
                AND ir.service_billed = 'RECOVERY'
                AND TRIM(COALESCE(it.barbuss_reference, '')) != ''
            WHERE it.transaction_type = 'Recovery'
                AND it.bank IN ('Global - VNB (USD)', 'Global - KBC (EUR)', 'Global - KBC (USD)')
            ORDER BY it.date_received DESC
        """
        df = pd.read_sql(query, conn)
        
        if not df.empty:
            df['date_received'] = pd.to_datetime(df['date_received'], errors='coerce')
            # Calculate aging (days from date to today)
            df['aging'] = (pd.Timestamp.now().normalize() - df['date_received']).dt.days
            # Calculate amount to be transferred (received - invoiced)
            # Only calculate if invoiced_amount is not 0 or null, otherwise set to 0
            df['amount_to_be_transferred'] = df.apply(
                lambda row: (row['received_amount'] if pd.notna(row['received_amount']) else 0) - (row['invoiced_amount'] if pd.notna(row['invoiced_amount']) else 0)
                if pd.notna(row['invoiced_amount']) and row['invoiced_amount'] != 0
                else 0,
                axis=1
            )
        
        return df
    finally:
        release_connection(conn)

def calculate_payment_status(row, debited_amount):
    """Calculate payment status based on available data."""
    barbuss_ref = row.get('barbuss_reference')
    invoice_num = row.get('invoice_number')
    invoiced_amt = row.get('invoiced_amount')
    credit_amt = row.get('amount')  # Amount from incoming_transfers (credit)
    
    # Check if reference exists
    if pd.isna(barbuss_ref) or not str(barbuss_ref).strip():
        return "Pending - No Reference"
    
    # Check if invoice exists
    if pd.isna(invoice_num) or invoice_num == 0:
        return "Pending - No Invoice"
    
    # Check if debit exists
    if pd.isna(debited_amount) or debited_amount == 0:
        return "Pending Payment"
    
    # Check if amounts match: debit_amount + invoiced_amount should equal credit_amount
    if pd.notna(invoiced_amt) and invoiced_amt > 0 and pd.notna(credit_amt) and credit_amt > 0:
        expected_total = debited_amount + invoiced_amt
        if abs(expected_total - credit_amt) < 0.01:  # Allow for small rounding differences
            return "Match - Invoice Paid"
        else:
            return "Check Amounts"
    
    return "Pending Payment"

# =============================================================================
# 6. ROLE CHECK & TAB LAYOUT
# =============================================================================

# Run Odoo column migration on startup (idempotent)
ensure_odoo_columns()

user_role = "ADMIN" if DEV_MODE else get_user_role(current_user)

if user_role == "ADMIN":
    tab1, tab2, tab5, tab6 = st.tabs([
        "Incoming Transfers",
        "Invoice Requests",
        "Admin",
        "Payments Tracker",
        # "Fake API"  # disabled for prod — re-enable: add back here + tab_fake_api below + restore if False below
    ])
else:
    tab1, tab2 = st.tabs([
        "Incoming Transfers",
        "Invoice Requests"
    ])

# =============================================================================
# TAB 1: INCOMING TRANSFERS
# =============================================================================

with tab1:
    st.subheader("Manage Expected Transfers")

    bank_options = [
        "Global - VNB (USD)", "Global - KBC (EUR)", "Global - KBC (USD)",
        "AF - FNB (ZAR)", "ANR - KBC (EUR)", "HSBC (UK)",
        "BA - SANTANDER (ARS)", "SP - SANTANDER (BRL)", "DF - BANCOMER (MXN)",
        "AND - GNB SUDAMERIS (COP)", "SCL - BICE (USD)", "SCL - BICE (CLP)",
        "LIQUIDADORES (CLP)"
    ]

    col_a, col_b = st.columns(2)

    with col_a.expander("Manual Single Entry"):
        with st.form("single_entry", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                date_val = st.date_input("Date")
                sender = st.text_input("Sender")
                amount = st.number_input("Amount", min_value=0.0, format="%.2f", step=0.0)
            with c2:
                bank = st.selectbox("Bank", bank_options)
                receipt = st.text_input("Receipt Number")
                ref = st.text_input("Barbuss Reference (Optional)")
                t_type = st.selectbox("Type", ["Collection", "Recovery", "TBD"])
            comments = st.text_area("Comments")
            
            st.markdown("##### BA Fields")
            ba1, ba2 = st.columns(2)
            with ba1:
                tpe_ba = st.selectbox("TPE?", ["NO", "YES"], key="tpe_ba_single")
                concepto = st.selectbox("Concepto", ["", "Oponente", "Recupero", "Liability", "Gastos", "Capital", "CCO"], key="concepto_single")
            with ba2:
                factura = st.text_input("Factura")
                concepto_2 = st.selectbox("Concepto 2", ["", "Oponente", "Recupero", "Liability", "Gastos", "Capital", "CCO"], key="concepto_2_single")

            if st.form_submit_button("Save"):
                if not sender or amount <= 0:
                    st.error("Please provide a Sender and an Amount.")
                else:
                    auto_currency = bank[bank.find("(")+1:bank.find(")")] if "(" in bank else "USD"
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            cur.execute("""
                                INSERT INTO incoming_transfers 
                                (date_received, client_name, amount, currency, barbuss_reference, 
                                 transaction_type, status, receipt_number, comments, bank,
                                 tpe_ba, factura, concepto, concepto_2) 
                                VALUES (%s, %s, %s, %s, %s, %s, 'pending', %s, %s, %s, %s, %s, %s, %s)
                            """, (date_val, sender[:500], safe_cast(amount), auto_currency, ref.upper(),
                                  t_type, receipt.strip() if receipt else None, comments, bank,
                                  tpe_ba, factura, concepto, concepto_2))
                            conn.commit()
                            st.success(f"Successfully added {sender}")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Database Error: {e}")
                        finally:
                            cur.close()
                            conn.close()

    with col_b.expander("Bulk Import (Excel/CSV)"):
        col_upload_transfer, col_template_transfer = st.columns([3, 1])
        with col_template_transfer:
            # Create template DataFrame with all columns including BA fields
            template_transfer_df = pd.DataFrame(columns=[
                'DATE', 'SENDER', 'AMOUNT', 'BANK', 'BARBUSS REFERENCE', 
                'TYPE', 'RECEIPT NUMBER', 'COMMENTS', 'TPE?', 'FACTURA', 
                'CONCEPTO', 'CONCEPTO 2'
            ])
            
            # Convert to Excel in memory
            from io import BytesIO
            buffer_transfer = BytesIO()
            with pd.ExcelWriter(buffer_transfer, engine='openpyxl') as writer:
                template_transfer_df.to_excel(writer, index=False, sheet_name='Incoming Transfers')
            buffer_transfer.seek(0)
            
            st.download_button(
                label="📥 Download Template",
                data=buffer_transfer,
                file_name="incoming_transfers_template.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                help="Download an Excel template for bulk upload (includes BA-specific fields)"
            )
        
        with col_upload_transfer:
            bulk_file = st.file_uploader("Upload Master List", type=["csv", "xlsx", "xls"])
        
        if bulk_file:
            try:
                df_bulk = pd.read_csv(bulk_file) if bulk_file.name.endswith('.csv') else pd.read_excel(bulk_file)
                df_bulk.columns = [str(c).strip().upper() for c in df_bulk.columns]
                
                # Check for required columns
                required_columns = ['DATE', 'SENDER', 'AMOUNT', 'BANK', 'TYPE']
                missing_columns = [col for col in required_columns if col not in df_bulk.columns]
                
                if missing_columns:
                    st.error(f"❌ Missing required column(s): {', '.join(missing_columns)}")
                else:
                    st.dataframe(df_bulk.head(5), use_container_width=True)
                    receipt_col = next((c for c in df_bulk.columns if 'RECEIPT' in c), None)
                    
                    if st.button("Confirm Bulk Load"):
                        conn = get_connection()
                        if conn:
                            cur = conn.cursor()
                            data_to_insert = []
                            skipped_rows = 0
                            
                            for idx, row in df_bulk.iterrows():
                                # Validate required fields for each row
                                parsed_date = pd.to_datetime(row.get('DATE'), errors='coerce')
                                sender = str(row.get('SENDER', '')).strip()
                                amount = clean_numeric(row.get('AMOUNT'))
                                bank = str(row.get('BANK', '')).strip()
                                trans_type = str(row.get('TYPE', '')).strip()
                                
                                # Validate bank is in the allowed list
                                if bank and bank not in bank_options:
                                    skipped_rows += 1
                                    continue
                                
                                # Skip row if any required field is missing or invalid
                                if pd.isnull(parsed_date) or not sender or not amount or amount <= 0 or not bank or not trans_type:
                                    skipped_rows += 1
                                    continue
                                
                                final_date = parsed_date.strftime('%Y-%m-%d')
                                auto_curr = bank[bank.find("(")+1:bank.find(")")] if "(" in bank else "USD"
                                raw_receipt = row.get(receipt_col)
                                final_receipt = str(raw_receipt).split('.')[0] if pd.notnull(raw_receipt) else None
                                
                                data_to_insert.append((
                                    final_date, sender[:500], safe_cast(amount),
                                    auto_curr, str(row.get('BARBUSS REFERENCE', '')).strip().upper(),
                                    trans_type, 'pending', final_receipt,
                                    str(row.get('COMMENTS', ''))[:1000], bank,
                                    str(row.get('TPE?', '')), str(row.get('FACTURA', '')),
                                    str(row.get('CONCEPTO', '')), str(row.get('CONCEPTO 2', ''))
                                ))
                            
                            if data_to_insert:
                                execute_values(cur, """
                                    INSERT INTO incoming_transfers 
                                    (date_received, client_name, amount, currency, barbuss_reference, 
                                     transaction_type, status, receipt_number, comments, bank,
                                     tpe_ba, factura, concepto, concepto_2) 
                                    VALUES %s""", data_to_insert)
                                conn.commit()
                                success_msg = f"✅ Successfully imported {len(data_to_insert)} transfer(s)!"
                                if skipped_rows > 0:
                                    success_msg += f" (Skipped {skipped_rows} row(s) with missing required fields)"
                                st.success(success_msg)
                            else:
                                st.warning(f"⚠️ No valid rows to import. All {skipped_rows} row(s) were missing required fields (DATE, SENDER, AMOUNT, BANK, or TYPE)")
                            
                            cur.close()
                            conn.close()
                            st.rerun()
            except Exception as e:
                st.error(f"Import Error: {e}")

    st.divider()

    # Admin-only bank update section
    if user_role == "ADMIN":
        update_col1, update_col2 = st.columns([3, 1])
        with update_col1:
            bank_to_update = st.selectbox("Select Bank to Update", bank_options, key="bank_update_selector")
        with update_col2:
            st.write("")  # Empty space to align button with dropdown
            st.write("")  # Additional spacing
            if st.button("⏱️ Update Time", key="update_bank_time_btn"):
                if update_bank_timestamp(bank_to_update):
                    st.success(f"✅ Updated timestamp for {bank_to_update}")
                    st.rerun()
        st.divider()

    col_view_title, col_filter, col_refresh = st.columns([2, 1, 0.5])
    with col_view_title:
        st.write("### Incoming Transfers")
    with col_filter:
        selected_bank = st.selectbox("Filter", ["All Banks"] + bank_options, label_visibility="collapsed")
    with col_refresh:
        if st.button("🔄 Refresh"):
            st.rerun()
    
    # Display last updated time for selected bank (for all users)
    if selected_bank != "All Banks":
        last_updated = get_bank_last_updated(selected_bank)
        if last_updated:
            from datetime import datetime
            if isinstance(last_updated, str):
                last_updated = datetime.fromisoformat(last_updated.replace('Z', '+00:00'))
            date_str = last_updated.strftime("%Y-%m-%d")
            st.info(f"📅 **{selected_bank}** was last updated on {date_str}")
        else:
            st.warning(f"⚠️ No update record found for **{selected_bank}**")

    # Use optimized function for better performance
    df_pending = get_pending_transfers(selected_bank if selected_bank != "All Banks" else None)
    
    @st.fragment
    def _transfers_editor_fragment():
        if user_role == "ADMIN":
            disabled_cols = ["id", "aging"]
        else:
            all_cols = df_pending.columns.tolist()
            allowed_cols = ["barbuss_reference", "comments", "factura", "concepto", "concepto_2"]
            disabled_cols = [c for c in all_cols if c not in allowed_cols]

        edited_df = st.data_editor(
            df_pending,
            column_config={
                "id": None,
                "currency": None,
                "status": None,
                "date_received": st.column_config.DateColumn("Date Received", format="DD/MM/YYYY"),
                "client_name": st.column_config.TextColumn("Sender Name"),
                "amount": st.column_config.NumberColumn("Amount", format="%.2f"),
                "bank": st.column_config.SelectboxColumn("Bank Account", options=bank_options),
                "aging": st.column_config.NumberColumn("Days Pending", format="%d d"),
                "receipt_number": st.column_config.TextColumn("Receipt Number"),
                "barbuss_reference": st.column_config.TextColumn("Barbuss Reference"),
                "transaction_type": st.column_config.TextColumn("Type"),
                "comments": st.column_config.TextColumn("Notes/Comments"),
                "tpe_ba": st.column_config.SelectboxColumn("TPE?", options=["NO", "YES"]),
                "factura": st.column_config.TextColumn("Factura"),
                "concepto": st.column_config.SelectboxColumn("Concepto", options=["", "Oponente", "Recupero", "Liability", "Gastos", "Capital", "CCO"]),
                "concepto_2": st.column_config.SelectboxColumn("Concepto 2", options=["", "Oponente", "Recupero", "Liability", "Gastos", "Capital", "CCO"])
            },
            disabled=disabled_cols,
            use_container_width=True,
            hide_index=True,
            key="main_transfer_editor_v4"
        )

        # Handle deletion for admin users using a separate interface
        if user_role == "ADMIN":
            with st.expander("🗑️ Delete Transfers"):
                st.write("**Filter transfers to delete:**")
                
                # Add filters
                col_date1, col_date2, col_ref = st.columns(3)
                with col_date1:
                    start_date = st.date_input("From Date", value=None, key="delete_start_date")
                with col_date2:
                    end_date = st.date_input("To Date", value=None, key="delete_end_date")
                with col_ref:
                    ref_search = st.text_input("Search Reference", key="delete_ref_search")
                
                # Filter the dataframe based on criteria
                filtered_df = df_pending.copy()
                
                if start_date:
                    filtered_df = filtered_df[filtered_df['date_received'] >= pd.Timestamp(start_date)]
                if end_date:
                    filtered_df = filtered_df[filtered_df['date_received'] <= pd.Timestamp(end_date)]
                if ref_search:
                    filtered_df = filtered_df[filtered_df['barbuss_reference'].str.contains(ref_search, case=False, na=False)]
                
                st.info(f"📊 Showing {len(filtered_df)} transfer(s) matching filters")
                
                if len(filtered_df) > 0:
                    # Create a list of transfer descriptions for selection
                    transfer_options = {}
                    for _, row in filtered_df.iterrows():
                        label = f"{row['date_received'].strftime('%d/%m/%Y') if pd.notna(row['date_received']) else 'N/A'} - {row['client_name']} - ${row['amount']:.2f} - {row['barbuss_reference']}"
                        transfer_options[label] = row['id']
                    
                    selected_transfers = st.multiselect(
                        "Select transfers to delete:",
                        options=list(transfer_options.keys()),
                        key="transfers_to_delete"
                    )
                    
                    if selected_transfers:
                        if st.button(f"🗑️ Confirm Delete ({len(selected_transfers)} transfer(s))", type="primary", key="confirm_delete_btn"):
                            ids_to_delete = [transfer_options[label] for label in selected_transfers]
                            conn = get_connection()
                            cur = conn.cursor()
                            try:
                                cur.execute("DELETE FROM incoming_transfers WHERE id IN %s", (tuple(safe_cast(r) for r in ids_to_delete),))
                                conn.commit()
                                st.success(f"✅ Deleted {len(ids_to_delete)} transfer(s)")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Delete Error: {e}")
                            finally:
                                cur.close()
                                conn.close()
                else:
                    st.warning("No transfers match the selected filters.")

        state = st.session_state.get("main_transfer_editor_v4", {})
        edits = state.get("edited_rows", {})
        
        if edits:
            conn = get_connection()
            cur = conn.cursor()
            try:
                for row_idx, changes in edits.items():
                    original_row = df_pending.iloc[row_idx]
                    row_id = original_row["id"]
                    for col, val in changes.items():
                        old_val = original_row[col]
                        log_audit("incoming_transfers", col, row_id, old_val, val)
                        cur.execute(f"UPDATE incoming_transfers SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                conn.commit()
                st.toast("Changes saved automatically!", icon="✅")
                pass  # No rerun needed
            except Exception as e:
                st.error(f"Update Error: {e}")
            finally:
                cur.close()
                conn.close()

    if df_pending is not None and not df_pending.empty:
        _transfers_editor_fragment()

# =============================================================================
# TAB 2: INVOICE REQUESTS
# =============================================================================

with tab2:
    st.subheader("Invoice Requests (New Version, please remember to select your form from the dropdown)")

    _fc1, _fc2 = st.columns([2, 1])
    with _fc1:
        form_type = st.selectbox("Please select your form according to your team", ["Global - UK - South Africa", "SCL", "AND", "DF", "BA", "LIQUIDADORES"], key="invoice_form_type")  # "Suite" disabled for prod — re-enable: add back to list + restore elif False blocks below
    with _fc2:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("Clear Session Cache", key="clear_cache_tab2"):
            current_form = st.session_state.get("invoice_form_type", "Global - UK - South Africa")
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.session_state["invoice_form_type"] = current_form
            st.rerun()

    # --- MANUAL ENTRY FORM ---
    if form_type == "Global - UK - South Africa":
      with st.expander("Manual Entry Form", expanded=False):
        service_billing_option = st.selectbox(
            "WHICH SERVICE ARE WE BILLING",
            ["RECOVERY", "GA/SALVAGE SAVINGS", "CREDIT NOTE", "OTHERS"],
            key="service_selector_v_rbac"
        )
        m_tpe_check = st.radio("THIRD PARTY EXPENSES?", ["NO", "YES"], horizontal=True, key="tpe_trigger_v_rbac")

        with st.form("invoice_form_rbac", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown("##### General Information")
            g1, g2, g3 = st.columns(3)
            with g1:
                m_date = st.date_input("Date", value=None)
                m_our_ref = st.text_input("O/Ref")
            with g2:
                m_invoice_to = st.text_input("Invoice to the name of - Company Name (city)")
                m_your_ref = st.text_input("Y/Ref - Client Reference")
            with g3:
                m_rec_group = st.selectbox("RECOVERY GROUP", ["BA", "SP", "SCL", "AND", "DF", "SAR", "ANR", "LON", "AF", "CEVERUM", "US", "MVD"])
                m_send_to = st.text_input("Send invoice to")

            st.divider()

            # Init variables
            m_assured, m_rec_curr, m_recovered_amt, m_received_amt = "", "", 0.0, 0.0
            m_received_on, m_credited_in, m_cn_reason, m_cn_cancels = None, "", "", ""
            m_barbuss_fees, final_type_service, final_comments = 0.0, "", ""
            m_payer, m_funds = "", ""
            tpe_inv_no, tpe_amt, tpe_comm = "", 0.0, ""

            if service_billing_option in ["RECOVERY", "GA/SALVAGE SAVINGS"]:
                st.markdown(f"### {service_billing_option} Details")
                r1, r2 = st.columns(2)
                with r1:
                    m_assured = st.text_input("ASSURED:*")
                    m_rec_curr = st.text_input("RECOVERED AMOUNT CURRENCY:*")
                    m_recovered_amt = st.number_input("RECOVERED OR SAVED AMOUNT:*", format="%.2f")
                    m_payer = st.text_input("PAYER (OPPONENT):*")
                with r2:
                    m_recv_curr_dummy = st.text_input("RECEIVED AMOUNT CURRENCY:*")
                    m_received_amt = st.number_input("RECEIVED AMOUNT:*", format="%.2f")
                    m_received_on = st.date_input("RECEIVED ON:*", value=None)
                    m_funds = st.text_input("FUNDS MUST BE TRANSFERRED TO:*")
                m_credited_in = st.selectbox("CREDITED IN:*", [
                    "Global - VNB (USD)", "Global - KBC (EUR)", "Global - KBC (USD)",
                    "AF - FNB (ZAR)", "ANR - KBC (EUR)", "HSBC (UK)",
                    "BA - SANTANDER (ARS)", "SP - SANTANDER (BRL)", "DF - BANCOMER (MXN)",
                    "AND - GNB SUDAMERIS (COP)", "SCL - BICE (USD)", "SCL - BICE (CLP)",
                    "LIQUIDADORES (CLP)", "CLIENT", "Other:"
                ])
                m_spec = st.radio("SPECIAL CONDITIONS?", ["NO", "YES"], key="spec_rec_rbac")
                m_spec_detail = st.text_area("SPECIFY CONDITIONS", key="detail_rec_rbac")
                m_manual_comments = st.text_area("COMMENTS", key="manual_comm_rec_rbac")
                final_comments = f"Spec: {m_spec} | {m_spec_detail} | {m_manual_comments}"

            elif service_billing_option == "CREDIT NOTE":
                st.markdown("### CREDIT NOTE Details")
                m_cn_cancels = st.text_input("INVOICE NUMBER IT CANCELS")
                m_cn_reason = st.selectbox("REASON:", ["INCORRECT ORDER", "CLIENT REQUEST", "BARBUSS REFERENCE", "OTHER"])
                final_comments = st.text_area("COMMENTS", key="comm_cn_rbac")

            elif service_billing_option == "OTHERS":
                st.markdown("### OTHERS Details")
                o1, o2 = st.columns(2)
                with o1:
                    final_type_service = st.selectbox("TYPE OF SERVICE:*", ["PROFESSIONAL FEES", "ADJUSTMENT FEES", "CONSULTANCY", "THIRD PARTY EXPENSES", "ETC"])
                    m_rec_curr = st.text_input("CURRENCY:*", key="curr_others_rbac")
                with o2:
                    m_barbuss_fees = st.number_input("BARBUSS FEES:*", format="%.2f")
                m_spec = st.radio("DOES THE INVOICE CARRY ANY SPECIAL CONDITIONS?", ["No", "Yes"], key="spec_others_rbac")
                m_spec_detail = st.text_area("SPECIFY SPECIAL CONDITIONS", key="detail_others_rbac")
                final_comments = f"Spec: {m_spec} | {m_spec_detail}"

            if m_tpe_check == "YES":
                st.divider()
                st.markdown("### TPE Details")
                tpe_inv_no = st.text_input("TPE INVOICE NUMBER*")
                tpe_amt = st.number_input("TPE AMOUNT*", format="%.2f")
                tpe_comm = st.text_area("TPE COMMENTS", key="comm_tpe_rbac")

            st.divider()
            m_attachments = st.file_uploader("Attach files (optional)", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"], key="inv_attachment", accept_multiple_files=True)

            if st.form_submit_button("Submit Request", type="primary"):
              if not m_our_ref.strip() and not m_invoice_to.strip() and not m_send_to.strip():
                st.warning("⚠️ Submission blocked — all fields appear blank. Please fill the form and try again.")
              else:
                conn = get_connection()
                if conn:
                    cur = conn.cursor()
                    try:
                        cur.execute("""
                            INSERT INTO invoice_requests (
                                request_date, invoice_to_name, send_invoice_to, our_ref, your_ref, recovery_group,
                                service_billed, assured_name, currency, recovered_amount, received_amount,
                                received_on, credited_in, payer_name, transfer_to_account, comments,
                                type_of_service, credit_note_reason, cancels_invoice, barbuss_fees,
                                tpe, tpe_amount, surveyor_invoice_ref, request_user
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                        """, (m_date, m_invoice_to, m_send_to, m_our_ref, m_your_ref, m_rec_group,
                              service_billing_option, m_assured, m_rec_curr, safe_cast(m_recovered_amt), safe_cast(m_received_amt),
                              m_received_on, m_credited_in, m_payer, m_funds, f"{final_comments} | TPE: {tpe_comm}",
                              final_type_service, m_cn_reason, m_cn_cancels, safe_cast(m_barbuss_fees),
                              m_tpe_check, safe_cast(tpe_amt), tpe_inv_no, current_user))
                        new_id = cur.fetchone()[0]

                        odoo_attachments = []
                        for uploaded_file in (m_attachments or []):
                            file_bytes = uploaded_file.read()
                            odoo_attachments.append((uploaded_file.name, file_bytes))
                            cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM invoice_attachments")
                            next_att_num = cur.fetchone()[0]
                            cur.execute("""
                                INSERT INTO invoice_attachments (invoice_request_id, attachment_number, attachment_name, attachment_data)
                                VALUES (%s, %s, %s, %s)
                            """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))

                        conn.commit()
                        st.success(f"Record saved!{f' ({len(m_attachments)} file(s) attached)' if m_attachments else ''}")
                        
                        # Prepare request data for email
                        request_data = {
                            'request_date': str(m_date) if m_date else 'N/A',
                            'our_ref': m_our_ref,
                            'your_ref': m_your_ref,
                            'invoice_to': m_invoice_to,
                            'send_to': m_send_to,
                            'recovery_group': m_rec_group,
                            'service_type': service_billing_option,
                            'assured': m_assured,
                            'currency': m_rec_curr,
                            'recovered_amount': f"{m_recovered_amt:,.2f}" if m_recovered_amt else 'N/A',
                            'received_amount': f"{m_received_amt:,.2f}" if m_received_amt else 'N/A',
                            'received_on': str(m_received_on) if m_received_on else 'N/A',
                            'credited_in': m_credited_in,
                            'payer': m_payer,
                            'transfer_to': m_funds,
                            'barbuss_fees': f"{m_barbuss_fees:,.2f}" if m_barbuss_fees else 'N/A',
                            'tpe': m_tpe_check,
                            'tpe_amount': f"{tpe_amt:,.2f}" if tpe_amt else 'N/A',
                            'surveyor_invoice': tpe_inv_no,
                            'credit_note_reason': m_cn_reason,
                            'cancels_invoice': m_cn_cancels,
                            'comments': f"{final_comments} | TPE: {tpe_comm}" if tpe_comm else final_comments
                        }
                        
                        send_invoice_request_confirmation(current_user, request_data)

                        # Push draft invoice to Odoo
                        odoo_move_id = push_invoice_to_odoo("global", request_data, new_id, attachments=odoo_attachments)
                        if odoo_move_id:
                            cur.execute("UPDATE invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                            conn.commit()

                        st.session_state.pop('df_view_invoice', None)
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

    elif form_type == "SCL":
      with st.expander("Manual Entry Form - SCL", expanded=False):
        SCL_CLIENTS = [
            "CHUBB", "ORION", "SURA", "LIBERTY", "ZURICH", "CONTINENTAL", "HDI",
            "SOUTHBRIDGE", "STARR", "BCI SEGUROS", "MAPFRE", "CONTEMPORA", "UNNIO",
            "FID", "CORE EXPORT", "COMUNIDAD EDIFICIO KENNEDY 6800", "NEXUS",
            "RENTA NACIONAL", "EXPORTADORA BRIX LTDA.",
            "COMERCIALIZADORA GARATE HRNOS. LTDA.", "CONSORCIO", "MAPFRE ARGENTINA",
            "HDI ARGENTINA", "SEGUROS GALICIA", "DWELLIGHT SPA", "AGROSUPER",
            "EXPORTADORA TRIOFRUT LIMITADA", "REALE Chile Seguros Generales S.A."
        ]

        with st.form("invoice_form_scl", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown("##### SCL Invoice Request")

            s1, s2 = st.columns(2)
            with s1:
                scl_fecha = st.date_input("FECHA", value=None, key="scl_fecha")
                scl_cliente = st.selectbox("CLIENTE", SCL_CLIENTS, key="scl_cliente")
                scl_siniestro = st.text_input("NUMERO DE SINIESTRO", key="scl_siniestro")
                scl_monto = st.number_input("MONTO RECUPERADO", format="%.2f", key="scl_monto")
            with s2:
                scl_tipo_doc = st.selectbox(
                    "TIPO DE DOCUMENTO A SOLICITAR",
                    ["FACTURA", "NOTA DE CREDITO", "FACTURA DE VENTA"],
                    key="scl_tipo_doc"
                )
                scl_contacto = st.text_input("NOMBRE CONTACTO + EMAIL", key="scl_contacto")
                scl_moneda = st.selectbox("MONEDA", ["USD", "CLP"], key="scl_moneda")
                scl_gastos = st.number_input("GASTOS DE TERCEROS", format="%.2f", key="scl_gastos")
            scl_ref = st.text_input("SCL (SCL-xxxxxx-xxx)", placeholder="SCL-123456-ABC", key="scl_ref")
            scl_comentarios = st.text_area("COMENTARIOS", key="scl_comentarios", height=100)
            scl_entro_el_recupero = st.selectbox("¿El recupero ingresó a nuestra cuenta?:", ["SI", "NO"], key="scl_entro_el_recupero")

            st.divider()
            scl_attachments = st.file_uploader(
                "Attach files (optional)",
                type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="scl_attachment", accept_multiple_files=True
            )

            if st.form_submit_button("Submit Request", type="primary"):
                ensure_scl_tables()
                conn = get_connection()
                if conn:
                    cur = conn.cursor()
                    try:
                        cur.execute("""
                            INSERT INTO scl_invoice_requests (
                                request_user, fecha, tipo_documento, cliente,
                                contacto_email, numero_siniestro, scl_ref,
                                monto_recuperado, moneda, gastos_terceros, comments,
                                entro_el_recupero
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                        """, (
                            current_user, scl_fecha, scl_tipo_doc, scl_cliente,
                            scl_contacto, scl_siniestro, scl_ref,
                            safe_cast(scl_monto), scl_moneda, safe_cast(scl_gastos),
                            scl_comentarios if scl_comentarios else None,
                            scl_entro_el_recupero if scl_entro_el_recupero else None
                        ))
                        new_id = cur.fetchone()[0]

                        odoo_attachments = []
                        for uploaded_file in (scl_attachments or []):
                            file_bytes = uploaded_file.read()
                            odoo_attachments.append((uploaded_file.name, file_bytes))
                            cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM scl_invoice_attachments")
                            next_att_num = cur.fetchone()[0]
                            cur.execute("""
                                INSERT INTO scl_invoice_attachments (scl_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                VALUES (%s, %s, %s, %s)
                            """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))

                        conn.commit()
                        st.success(f"Record saved!{f' ({len(scl_attachments)} file(s) attached)' if scl_attachments else ''}")

                        request_data = {
                            'request_date': str(scl_fecha) if scl_fecha else 'N/A',
                            'our_ref': scl_siniestro,
                            'scl_ref': scl_ref,
                            'invoice_to': scl_cliente,
                            'send_to': scl_contacto,
                            'recovery_group': 'SCL',
                            'service_type': scl_tipo_doc,
                            'currency': scl_moneda,
                            'recovered_amount': f"{scl_monto:,.2f}" if scl_monto else 'N/A',
                            'tpe_amount': f"{scl_gastos:,.2f}" if scl_gastos else 'N/A',
                            'comments': scl_comentarios or ''
                        }
                        
                        send_invoice_request_confirmation(current_user, request_data)
                        send_scl_invoice_notification(request_data)

                        # Push draft invoice to Odoo
                        odoo_move_id = push_invoice_to_odoo("scl", request_data, new_id, attachments=odoo_attachments)
                        if odoo_move_id:
                            cur.execute("UPDATE scl_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                            conn.commit()

                        if 'df_scl_view' in st.session_state:
                            del st.session_state['df_scl_view']
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

      with st.expander("Bulk Upload - SCL (Excel)", expanded=False):
        col_upload_scl, col_template_scl = st.columns([3, 1])
        with col_template_scl:
            template_scl_df = pd.DataFrame({
                'FECHA': ['15/04/2026', '16/04/2026'],
                'TIPO DOCUMENTO': ['FACTURA', 'NOTA DE CREDITO'],
                'CLIENTE': ['CHUBB', 'SURA'],
                'CONTACTO + EMAIL': ['Juan Perez juan.perez@chubb.com', 'Maria Lopez maria.lopez@sura.cl'],
                'N° SINIESTRO': ['SIN-001234', 'SIN-005678'],
                'SCL REF': ['SCL-123456-ABC', 'SCL-654321-XYZ'],
                'MONTO RECUPERADO': [15000.00, 8500.50],
                'MONEDA': ['USD', 'CLP'],
                'GASTOS TERCEROS': [500.00, 0],
                'FACTURA': ['', ''],
                'NOTA DE CREDITO': ['', ''],
                'COMMENTS': ['Recovery case', ''],
                'ENTRO EL RECUPERO?': ['', '']
            })
            from io import BytesIO
            buffer_scl = BytesIO()
            with pd.ExcelWriter(buffer_scl, engine='openpyxl') as writer:
                template_scl_df.to_excel(writer, index=False, sheet_name='SCL Invoice Requests')
            buffer_scl.seek(0)
            st.download_button(
                label="📥 Download Template",
                data=buffer_scl,
                file_name="scl_invoice_requests_template.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                help="Download an Excel template with all SCL invoice request fields",
                key="scl_bulk_template_btn"
            )
        with col_upload_scl:
            scl_bulk_file = st.file_uploader("Upload Excel", type=["xlsx", "xls"], key="scl_bulk_upload")
        if scl_bulk_file:
            try:
                if scl_bulk_file.name.endswith('.xlsx'):
                    df_scl_bulk = pd.read_excel(scl_bulk_file, engine='openpyxl', converters={'FECHA': str})
                else:
                    df_scl_bulk = pd.read_excel(scl_bulk_file, engine='xlrd', converters={'FECHA': str})
                df_scl_bulk.columns = [str(c).strip().upper() for c in df_scl_bulk.columns]
                st.dataframe(df_scl_bulk.head(5), use_container_width=True)

                if st.button("Confirm Bulk Import", key="confirm_scl_bulk"):
                    ensure_scl_tables()
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            data_to_insert = []
                            skipped_rows = 0
                            for idx, row in df_scl_bulk.iterrows():
                                cliente = str(row.get('CLIENTE', '')).strip()
                                scl_ref_val = str(row.get('SCL REF', '')).strip()

                                if not cliente and not scl_ref_val:
                                    skipped_rows += 1
                                    continue

                                raw_fecha = row.get('FECHA')
                                parsed_fecha = None
                                if pd.notnull(raw_fecha):
                                    parsed_fecha = pd.to_datetime(raw_fecha, format='%d/%m/%Y', errors='coerce')
                                    if pd.isnull(parsed_fecha):
                                        parsed_fecha = pd.to_datetime(raw_fecha, dayfirst=True, errors='coerce')
                                final_fecha = parsed_fecha.date() if pd.notnull(parsed_fecha) else None

                                tipo_doc = str(row.get('TIPO DOCUMENTO', '')).strip()
                                contacto = str(row.get('CONTACTO + EMAIL', '')).strip()
                                siniestro = str(row.get('N° SINIESTRO', str(row.get('N SINIESTRO', '')))).strip()
                                moneda = str(row.get('MONEDA', '')).strip()
                                monto = clean_numeric(row.get('MONTO RECUPERADO'))
                                gastos = clean_numeric(row.get('GASTOS TERCEROS'))
                                factura_val = clean_numeric(row.get('FACTURA'))
                                nc_val = str(row.get('NOTA DE CREDITO', '')).strip()
                                comments_val = str(row.get('COMMENTS', '')).strip()
                                entro_el_recupero_val = str(row.get('ENTRO EL RECUPERO?', '')).strip()

                                data_to_insert.append((
                                    current_user, final_fecha, tipo_doc, cliente,
                                    contacto, siniestro, scl_ref_val,
                                    safe_cast(monto) if monto else 0,
                                    moneda if moneda else 'USD',
                                    safe_cast(gastos) if gastos else 0,
                                    safe_cast(int(factura_val)) if factura_val else None,
                                    nc_val if nc_val else None,
                                    comments_val if comments_val else None,
                                    entro_el_recupero_val if entro_el_recupero_val else None
                                ))

                            if data_to_insert:
                                execute_values(cur, """
                                    INSERT INTO scl_invoice_requests (
                                        request_user, fecha, tipo_documento, cliente,
                                        contacto_email, numero_siniestro, scl_ref,
                                        monto_recuperado, moneda, gastos_terceros,
                                        factura, nota_de_credito, comments,
                                        entro_el_recupero
                                    ) VALUES %s
                                """, data_to_insert)
                                conn.commit()
                                success_msg = f"✅ Successfully imported {len(data_to_insert)} SCL record(s)!"
                                if skipped_rows > 0:
                                    success_msg += f" (Skipped {skipped_rows} row(s) with missing CLIENTE and SCL REF)"
                                st.success(success_msg)
                                if 'df_scl_view' in st.session_state:
                                    del st.session_state['df_scl_view']
                            else:
                                st.warning(f"⚠️ No valid rows to import. All {skipped_rows} row(s) were missing required fields (CLIENTE or SCL REF)")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Import Error: {e}")
                        finally:
                            cur.close()
                            conn.close()
            except Exception as e:
                st.error(f"File Read Error: {e}")

    elif form_type == "AND":
      with st.expander("Manual Entry Form - AND", expanded=False):
        anr_tipo = st.selectbox(
            "TIPO DE SOLICITUD",
            ["HONORARIOS", "GASTOS DE TERCEROS"],
            key="anr_tipo_solicitud"
        )
        # Show incluye_gastos outside form so it triggers rerun for dynamic fields
        anr_incluye_gastos = "NO"
        if anr_tipo == "HONORARIOS":
            anr_incluye_gastos = st.selectbox(
                "¿SE INCLUYEN GASTOS DE TERCEROS EN LA FACTURA FINAL DE HONORARIOS?",
                ["NO", "SI"],
                key="anr_h_incluye_gastos"
            )

        with st.form("invoice_form_anr", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown(f"##### AND Invoice Request – {anr_tipo}")

            if anr_tipo == "HONORARIOS":
                a1, a2 = st.columns(2)
                with a1:
                    anr_cliente = st.text_input("CLIENTE", key="anr_h_cliente")
                    anr_nuestra_ref = st.text_input("NUESTRA REFERENCIA", key="anr_h_nuestra_ref")
                    anr_ref_cliente = st.text_input("REFERENCIA CLIENTE", key="anr_h_ref_cliente")
                    anr_oponente = st.text_input("OPONENTE", key="anr_h_oponente")
                    anr_hon_recupero = st.text_input("HONORARIOS RECUPERO (ACLARAR MONEDA COP O USD)", placeholder="En caso de no corresponder poner NO", key="anr_h_recupero")
                with a2:
                    anr_hon_claims = st.text_input("HONORARIOS CLAIMS COORDINATION (ACLARAR MONEDA COP O USD)", placeholder="En caso de no corresponder poner NO", key="anr_h_claims")
                    anr_servicios = st.text_input("SERVICIOS DE LIABILITY", placeholder="En caso de no corresponder poner NO", key="anr_h_liability")
                    anr_observaciones = st.text_area("OBSERVACIONES", key="anr_h_observaciones")

                # --- Dynamic GASTOS DE TERCEROS fields when incluye_gastos = SI ---
                anr_cliente_tpe = ""
                anr_nuestra_ref_tpe = ""
                anr_ref_cliente_tpe = ""
                anr_tipo_proceso = ""
                anr_nombre_proveedor = ""
                anr_monto_adelanto = ""
                anr_nombre_oponente = ""
                anr_gasto_pagar = ""
                anr_comentarios = ""
                if anr_incluye_gastos == "SI":
                    st.divider()
                    st.markdown("##### Gastos de Terceros (incluidos en factura)")
                    t1, t2 = st.columns(2)
                    with t1:
                        anr_cliente_tpe = st.text_input("CLIENTE (TPE)", key="anr_ht_cliente")
                        anr_tipo_proceso = st.text_input("TIPO DE PROCESO", key="anr_ht_tipo_proceso")
                        anr_nuestra_ref_tpe = st.text_input("NUESTRA REFERENCIA (TPE)", key="anr_ht_nuestra_ref")
                        anr_ref_cliente_tpe = st.text_input("REFERENCIA CLIENTE (TPE)", key="anr_ht_ref_cliente")
                        anr_nombre_proveedor = st.text_input("NOMBRE DEL PROVEEDOR DEL SERVICIO (CORRESPONSAL, ETC.)", key="anr_ht_proveedor")
                    with t2:
                        anr_monto_adelanto = st.text_input("MONTO DEL ADELANTO (ACLARAR MONEDA COP O USD)", key="anr_ht_monto")
                        anr_nombre_oponente = st.text_input("NOMBRE DEL OPONENTE", key="anr_ht_oponente")
                        anr_gasto_pagar = st.selectbox(
                            "EL GASTO DEBE SER PAGADO O REINTEGRADO?",
                            ["A PAGAR POR BARBUSS", "A REINTEGRAR AL CLAIM HANDLER"],
                            key="anr_ht_gasto_pagar"
                        )
                        anr_comentarios = st.text_area("COMENTARIOS ADICIONALES", key="anr_ht_comentarios")

                st.divider()
                anr_attachments = st.file_uploader(
                    "Attach files (optional)",
                    type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                    key="anr_h_attachment", accept_multiple_files=True
                )

                if st.form_submit_button("Submit Request", type="primary"):
                    ensure_anr_tables()
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            cur.execute("""
                                INSERT INTO anr_invoice_requests (
                                    request_user, tipo_solicitud, cliente,
                                    nuestra_referencia, referencia_cliente, oponente,
                                    honorarios_recupero, honorarios_claims_coordination,
                                    servicios_liability, observaciones, incluye_gastos_terceros,
                                    cliente_tpe, nuestra_referencia_tpe, referencia_cliente_tpe,
                                    tipo_proceso, nombre_proveedor, monto_adelanto,
                                    nombre_oponente, gasto_pagar_o_reintegrar, comentarios_adicionales
                                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                RETURNING id
                            """, (
                                current_user, anr_tipo, anr_cliente,
                                anr_nuestra_ref, anr_ref_cliente, anr_oponente,
                                anr_hon_recupero, anr_hon_claims,
                                anr_servicios, anr_observaciones, anr_incluye_gastos,
                                anr_cliente_tpe, anr_nuestra_ref_tpe, anr_ref_cliente_tpe,
                                anr_tipo_proceso, anr_nombre_proveedor, anr_monto_adelanto,
                                anr_nombre_oponente, anr_gasto_pagar, anr_comentarios
                            ))
                            new_id = cur.fetchone()[0]
                            odoo_attachments = []
                            for uploaded_file in (anr_attachments or []):
                                file_bytes = uploaded_file.read()
                                odoo_attachments.append((uploaded_file.name, file_bytes))
                                cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM anr_invoice_attachments")
                                next_att_num = cur.fetchone()[0]
                                cur.execute("""
                                    INSERT INTO anr_invoice_attachments (anr_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                    VALUES (%s, %s, %s, %s)
                                """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))
                            conn.commit()
                            st.success(f"Record saved!{f' ({len(anr_attachments)} file(s) attached)' if anr_attachments else ''}")

                            request_data = {
                                'request_date': 'N/A',
                                'our_ref': anr_nuestra_ref,
                                'your_ref': anr_ref_cliente,
                                'invoice_to': anr_cliente,
                                'send_to': 'N/A',
                                'recovery_group': 'AND',
                                'service_type': anr_tipo,
                                'honorarios_recupero': anr_hon_recupero,
                                'honorarios_claims_coordination': anr_hon_claims,
                                'servicios_liability': anr_servicios,
                                'comments': anr_observaciones
                            }
                            try:
                                send_invoice_request_confirmation(current_user, request_data)
                            except Exception as email_err:
                                st.toast(f"⚠️ Email notification failed: {email_err}", icon="⚠️")

                            # Push draft invoice to Odoo
                            odoo_move_id = push_invoice_to_odoo("and", request_data, new_id, attachments=odoo_attachments)
                            if odoo_move_id:
                                cur.execute("UPDATE anr_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                                conn.commit()

                            if 'df_anr_view' in st.session_state:
                                del st.session_state['df_anr_view']
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {e}")
                        finally:
                            conn.close()

            else:  # GASTOS DE TERCEROS (standalone)
                a1, a2 = st.columns(2)
                with a1:
                    anr_cliente_tpe = st.text_input("CLIENTE", key="anr_g_cliente")
                    anr_tipo_proceso = st.text_input("TIPO DE PROCESO", key="anr_g_tipo_proceso")
                    anr_nuestra_ref_tpe = st.text_input("NUESTRA REFERENCIA", key="anr_g_nuestra_ref")
                    anr_ref_cliente_tpe = st.text_input("REFERENCIA CLIENTE", key="anr_g_ref_cliente")
                    anr_nombre_proveedor = st.text_input("NOMBRE DEL PROVEEDOR DEL SERVICIO (CORRESPONSAL, ETC.)", key="anr_g_proveedor")
                with a2:
                    anr_monto_adelanto = st.text_input("MONTO DEL ADELANTO (ACLARAR MONEDA COP O USD)", key="anr_g_monto")
                    anr_nombre_oponente = st.text_input("NOMBRE DEL OPONENTE", key="anr_g_oponente")
                    anr_gasto_pagar = st.selectbox(
                        "EL GASTO DEBE SER PAGADO O REINTEGRADO?",
                        ["A PAGAR POR BARBUSS", "A REINTEGRAR AL CLAIM HANDLER"],
                        key="anr_g_gasto_pagar"
                    )
                    anr_comentarios = st.text_area("COMENTARIOS ADICIONALES", key="anr_g_comentarios")

                st.divider()
                anr_attachments = st.file_uploader(
                    "Attach files (optional)",
                    type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                    key="anr_g_attachment", accept_multiple_files=True
                )

                if st.form_submit_button("Submit Request", type="primary"):
                    ensure_anr_tables()
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            cur.execute("""
                                INSERT INTO anr_invoice_requests (
                                    request_user, tipo_solicitud,
                                    cliente_tpe, nuestra_referencia_tpe, referencia_cliente_tpe,
                                    tipo_proceso, nombre_proveedor, monto_adelanto,
                                    nombre_oponente, gasto_pagar_o_reintegrar, comentarios_adicionales
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                RETURNING id
                            """, (
                                current_user, anr_tipo,
                                anr_cliente_tpe, anr_nuestra_ref_tpe, anr_ref_cliente_tpe,
                                anr_tipo_proceso, anr_nombre_proveedor, anr_monto_adelanto,
                                anr_nombre_oponente, anr_gasto_pagar, anr_comentarios
                            ))
                            new_id = cur.fetchone()[0]
                            odoo_attachments = []
                            for uploaded_file in (anr_attachments or []):
                                file_bytes = uploaded_file.read()
                                odoo_attachments.append((uploaded_file.name, file_bytes))
                                cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM anr_invoice_attachments")
                                next_att_num = cur.fetchone()[0]
                                cur.execute("""
                                    INSERT INTO anr_invoice_attachments (anr_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                    VALUES (%s, %s, %s, %s)
                                """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))
                            conn.commit()
                            st.success(f"Record saved!{f' ({len(anr_attachments)} file(s) attached)' if anr_attachments else ''}")
                            request_data = {
                                'request_date': 'N/A',
                                'our_ref': anr_nuestra_ref_tpe,
                                'your_ref': anr_ref_cliente_tpe,
                                'invoice_to': anr_cliente_tpe,
                                'send_to': 'N/A',
                                'recovery_group': 'AND',
                                'service_type': anr_tipo,
                                'monto_adelanto': anr_monto_adelanto,
                                'comments': anr_comentarios
                            }
                            try:
                                send_invoice_request_confirmation(current_user, request_data)
                            except Exception as email_err:
                                st.toast(f"⚠️ Email notification failed: {email_err}", icon="⚠️")

                            # Push draft invoice to Odoo
                            odoo_move_id = push_invoice_to_odoo("and", request_data, new_id, attachments=odoo_attachments)
                            if odoo_move_id:
                                cur.execute("UPDATE anr_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                                conn.commit()

                            if 'df_anr_view' in st.session_state:
                                del st.session_state['df_anr_view']
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {e}")
                        finally:
                            conn.close()

    elif form_type == "DF":
      with st.expander("Manual Entry Form - DF", expanded=False):
        DF_CLIENTS = [
            "Afirme", "AIG Seguros Mexico S.A de C.V.", "AXA Seguros SA de CV",
            "Chubb Seguros S.A. (México)", "GMX Seguros S.A. (GRUPO MEXICANO DE SEGUROS)",
            "HDI Seguros S.A de C.V. (México)", "Inbursa",
            "Allianz Mexico S.A. Compañia de Seguros", "Mapfre México S.A.",
            "Seguros Sura S.A de C.V. (México)",
            "Tokio Marine Compañía de Seguros S.A. de C.V.",
            "Zurich Compañía de Seguros S.A. (México)",
            "SOMPO Seguros México S.A. de C.V.", "Liberty Fianzas",
            "Berkley International Seguros México S.A. de C.V.",
            "ASSA Compañía de Seguros S.A. (Costa Rica)"
        ]

        df_tipo = st.selectbox(
            "TIPO DE SOLICITUD",
            ["HONORARIOS", "GASTOS DE TERCEROS"],
            key="df_tipo_solicitud"
        )
        df_incluye_gastos = "NO"
        if df_tipo == "HONORARIOS":
            df_incluye_gastos = st.selectbox(
                "¿SE INCLUYEN GASTOS DE TERCEROS EN LA FACTURA FINAL DE HONORARIOS?",
                ["NO", "SI"],
                key="df_h_incluye_gastos"
            )

        with st.form("invoice_form_df", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown(f"##### DF Invoice Request – {df_tipo}")

            if df_tipo == "HONORARIOS":
                a1, a2 = st.columns(2)
                with a1:
                    df_cliente = st.selectbox("CLIENTE (EN CASO DE NO ENCONTRAR EL QUE CORRESPONDA, NOTIFICAR AL ÁREA DE ADMINISTRACIÓN)", DF_CLIENTS, key="df_h_cliente")
                    df_tipo_caso = st.selectbox("TIPO DE CASO", ["TERRESTRE", "FERROVIARIO", "MARITIMO", "RESPONSABILIDAD CIVIL", "OTRO"], key="df_h_tipo_caso")
                    df_si_eligio_otro = ""
                    if df_tipo_caso == "OTRO":
                        df_si_eligio_otro = st.text_input("SI ELIGIÓ OTRO, ESPECIFIQUE", key="df_h_otro")
                    df_nuestra_ref = st.text_input("NUESTRA REFERENCIA", key="df_h_nuestra_ref")
                    df_siniestro = st.text_input("SINIESTRO", key="df_h_siniestro")
                with a2:
                    df_poliza = st.text_input("POLIZA", key="df_h_poliza")
                    df_recupero = st.text_input("RECUPERO (ACLARAR MONEDA MXN O USD)", key="df_h_recupero")
                    df_oponente = st.text_input("OPONENTE", key="df_h_oponente")
                    df_fecha_pago = st.date_input("FECHA DE PAGO", value=None, key="df_h_fecha_pago")

                # --- Dynamic GASTOS DE TERCEROS fields when incluye_gastos = SI ---
                df_cliente_tpe = ""
                df_tipo_proceso = ""
                df_nuestra_ref_tpe = ""
                df_siniestro_tpe = ""
                df_poliza_tpe = ""
                df_nombre_proveedor = ""
                df_monto_adelanto = ""
                df_nombre_oponente = ""
                df_gasto_pagar = ""
                df_comentarios_tpe = ""
                if df_incluye_gastos == "SI":
                    st.divider()
                    st.markdown("##### Gastos de Terceros (incluidos en factura)")
                    t1, t2 = st.columns(2)
                    with t1:
                        df_cliente_tpe = st.selectbox("CLIENTE (TPE)", DF_CLIENTS, key="df_ht_cliente")
                        df_tipo_proceso = st.text_input("TIPO DE PROCESO", key="df_ht_tipo_proceso")
                        df_nuestra_ref_tpe = st.text_input("NUESTRA REFERENCIA (TPE)", key="df_ht_nuestra_ref")
                        df_siniestro_tpe = st.text_input("SINIESTRO (TPE)", key="df_ht_siniestro")
                        df_poliza_tpe = st.text_input("POLIZA (TPE)", key="df_ht_poliza")
                    with t2:
                        df_nombre_proveedor = st.text_input("NOMBRE DEL PROVEEDOR DEL SERVICIO (CORRESPONSAL, ETC.)", key="df_ht_proveedor")
                        df_monto_adelanto = st.text_input("MONTO DEL ADELANTO (ACLARAR MONEDA MXN O USD)", key="df_ht_monto")
                        df_nombre_oponente = st.text_input("NOMBRE DEL OPONENTE", key="df_ht_oponente")
                        df_gasto_pagar = st.selectbox(
                            "EL GASTO DEBE SER PAGADO O REINTEGRADO?",
                            ["A PAGAR POR BARBUSS", "A REINTEGRAR AL CLAIM HANDLER"],
                            key="df_ht_gasto_pagar"
                        )
                        df_comentarios_tpe = st.text_area("COMENTARIOS (TPE)", key="df_ht_comentarios")

                st.divider()
                df_attachments = st.file_uploader(
                    "Attach files (optional)",
                    type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                    key="df_h_attachment", accept_multiple_files=True
                )

                if st.form_submit_button("Submit Request", type="primary"):
                    ensure_df_tables()
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            cur.execute("""
                                INSERT INTO df_invoice_requests (
                                    request_user, tipo_solicitud, cliente, tipo_caso, si_eligio_otro,
                                    nuestra_referencia, siniestro, poliza, recupero, oponente, fecha_pago,
                                    incluye_gastos_terceros,
                                    cliente_tpe, tipo_proceso, nuestra_referencia_tpe, siniestro_tpe,
                                    poliza_tpe, nombre_proveedor, monto_adelanto, nombre_oponente,
                                    gasto_pagar_o_reintegrar, comentarios_tpe
                                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                RETURNING id
                            """, (
                                current_user, df_tipo, df_cliente, df_tipo_caso, df_si_eligio_otro,
                                df_nuestra_ref, df_siniestro, df_poliza, df_recupero, df_oponente, df_fecha_pago,
                                df_incluye_gastos,
                                df_cliente_tpe, df_tipo_proceso, df_nuestra_ref_tpe, df_siniestro_tpe,
                                df_poliza_tpe, df_nombre_proveedor, df_monto_adelanto, df_nombre_oponente,
                                df_gasto_pagar, df_comentarios_tpe
                            ))
                            new_id = cur.fetchone()[0]
                            odoo_attachments = []
                            for uploaded_file in (df_attachments or []):
                                file_bytes = uploaded_file.read()
                                odoo_attachments.append((uploaded_file.name, file_bytes))
                                cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM df_invoice_attachments")
                                next_att_num = cur.fetchone()[0]
                                cur.execute("""
                                    INSERT INTO df_invoice_attachments (df_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                    VALUES (%s, %s, %s, %s)
                                """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))
                            conn.commit()
                            st.success(f"Record saved!{f' ({len(df_attachments)} file(s) attached)' if df_attachments else ''}")
                            request_data = {
                                'request_date': str(df_fecha_pago) if df_fecha_pago else 'N/A',
                                'our_ref': df_nuestra_ref,
                                'your_ref': df_siniestro,
                                'invoice_to': df_cliente,
                                'send_to': 'N/A',
                                'recovery_group': 'DF',
                                'service_type': df_tipo,
                                'recovered_amount': df_recupero,
                                'comments': '',
                                # TPE (third-party expenses) details when included with honorarios
                                'incluye_gastos_terceros': df_incluye_gastos,
                                'cliente_tpe': df_cliente_tpe,
                                'tipo_proceso_tpe': df_tipo_proceso,
                                'nuestra_referencia_tpe': df_nuestra_ref_tpe,
                                'siniestro_tpe': df_siniestro_tpe,
                                'poliza_tpe': df_poliza_tpe,
                                'nombre_proveedor_tpe': df_nombre_proveedor,
                                'monto_adelanto': df_monto_adelanto,
                                'nombre_oponente_tpe': df_nombre_oponente,
                                'gasto_pagar_o_reintegrar': df_gasto_pagar,
                                'comentarios_tpe': df_comentarios_tpe,
                            }
                            send_invoice_request_confirmation(current_user, request_data)

                            # Push draft invoice to Odoo
                            odoo_move_id = push_invoice_to_odoo("df", request_data, new_id, attachments=odoo_attachments)
                            if odoo_move_id:
                                cur.execute("UPDATE df_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                                conn.commit()

                            if 'df_df_view' in st.session_state:
                                del st.session_state['df_df_view']
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {e}")
                        finally:
                            conn.close()

            else:  # GASTOS DE TERCEROS (standalone)
                a1, a2 = st.columns(2)
                with a1:
                    df_cliente_tpe = st.selectbox("CLIENTE (TPE) (EN CASO DE NO ENCONTRAR EL QUE CORRESPONDA, NOTIFICAR AL ÁREA DE ADMINISTRACIÓN)", DF_CLIENTS, key="df_g_cliente")
                    df_tipo_proceso = st.text_input("TIPO DE PROCESO", key="df_g_tipo_proceso")
                    df_nuestra_ref_tpe = st.text_input("NUESTRA REFERENCIA", key="df_g_nuestra_ref")
                    df_siniestro_tpe = st.text_input("SINIESTRO", key="df_g_siniestro")
                    df_poliza_tpe = st.text_input("POLIZA", key="df_g_poliza")
                with a2:
                    df_nombre_proveedor = st.text_input("NOMBRE DEL PROVEEDOR DEL SERVICIO (CORRESPONSAL, ETC.)", key="df_g_proveedor")
                    df_monto_adelanto = st.text_input("MONTO DEL ADELANTO (ACLARAR MONEDA MXN O USD)", key="df_g_monto")
                    df_nombre_oponente = st.text_input("NOMBRE DEL OPONENTE", key="df_g_oponente")
                    df_gasto_pagar = st.selectbox(
                        "EL GASTO DEBE SER PAGADO O REINTEGRADO?",
                        ["A PAGAR POR BARBUSS", "A REINTEGRAR AL CLAIM HANDLER"],
                        key="df_g_gasto_pagar"
                    )
                    df_comentarios_tpe = st.text_area("COMENTARIOS", key="df_g_comentarios")

                st.divider()
                df_attachments = st.file_uploader(
                    "Attach files (optional)",
                    type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                    key="df_g_attachment", accept_multiple_files=True
                )

                if st.form_submit_button("Submit Request", type="primary"):
                    ensure_df_tables()
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            cur.execute("""
                                INSERT INTO df_invoice_requests (
                                    request_user, tipo_solicitud,
                                    cliente_tpe, tipo_proceso, nuestra_referencia_tpe, siniestro_tpe,
                                    poliza_tpe, nombre_proveedor, monto_adelanto, nombre_oponente,
                                    gasto_pagar_o_reintegrar, comentarios_tpe
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                RETURNING id
                            """, (
                                current_user, df_tipo,
                                df_cliente_tpe, df_tipo_proceso, df_nuestra_ref_tpe, df_siniestro_tpe,
                                df_poliza_tpe, df_nombre_proveedor, df_monto_adelanto, df_nombre_oponente,
                                df_gasto_pagar, df_comentarios_tpe
                            ))
                            new_id = cur.fetchone()[0]
                            odoo_attachments = []
                            for uploaded_file in (df_attachments or []):
                                file_bytes = uploaded_file.read()
                                odoo_attachments.append((uploaded_file.name, file_bytes))
                                cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM df_invoice_attachments")
                                next_att_num = cur.fetchone()[0]
                                cur.execute("""
                                    INSERT INTO df_invoice_attachments (df_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                    VALUES (%s, %s, %s, %s)
                                """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))
                            conn.commit()
                            st.success(f"Record saved!{f' ({len(df_attachments)} file(s) attached)' if df_attachments else ''}")
                            request_data = {
                                'request_date': 'N/A',
                                'our_ref': df_nuestra_ref_tpe,
                                'your_ref': df_siniestro_tpe,
                                'invoice_to': df_cliente_tpe,
                                'send_to': 'N/A',
                                'recovery_group': 'DF',
                                'service_type': df_tipo,
                                'comments': df_comentarios_tpe,
                                # Standalone TPE — full detail for Odoo invoice line / narration
                                'incluye_gastos_terceros': 'SI',
                                'cliente_tpe': df_cliente_tpe,
                                'tipo_proceso_tpe': df_tipo_proceso,
                                'nuestra_referencia_tpe': df_nuestra_ref_tpe,
                                'siniestro_tpe': df_siniestro_tpe,
                                'poliza_tpe': df_poliza_tpe,
                                'nombre_proveedor_tpe': df_nombre_proveedor,
                                'monto_adelanto': df_monto_adelanto,
                                'nombre_oponente_tpe': df_nombre_oponente,
                                'gasto_pagar_o_reintegrar': df_gasto_pagar,
                                'comentarios_tpe': df_comentarios_tpe,
                            }
                            send_invoice_request_confirmation(current_user, request_data)

                            # Push draft invoice to Odoo
                            odoo_move_id = push_invoice_to_odoo("df", request_data, new_id, attachments=odoo_attachments)
                            if odoo_move_id:
                                cur.execute("UPDATE df_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                                conn.commit()

                            if 'df_df_view' in st.session_state:
                                del st.session_state['df_df_view']
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {e}")
                        finally:
                            conn.close()

    elif form_type == "BA":
      with st.expander("Manual Entry Form - BA", expanded=False):
        ba_tipo_pedido = st.selectbox(
            "TIPO DE PEDIDO",
            ["Factura", "Nota de crédito"],
            key="ba_tipo_pedido"
        )

        with st.form("invoice_form_ba", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown(f"##### BA Invoice Request – {ba_tipo_pedido}")

            BA_SERVICIOS = [
                "(01) Honorarios profesionales por gestion de recupero",
                "(02) Honorarios profesionales",
                "(06) Gastos de terceros",
                "(20) Honorarios profesionales por gestión de siniestro",
            ]

            ba_cliente_cuit = ""
            ba_ref_barbuss = ""
            ba_ref_cliente = ""
            ba_servicio = ""
            ba_monto_rec = ""
            ba_monto_fact = ""
            ba_monto_gastos = ""
            ba_caso_anular = ""
            ba_cn_reason = ""
            ba_caso_anular_comments = ""

            if ba_tipo_pedido == "Factura":
                b1, b2 = st.columns(2)
                with b1:
                    ba_cliente_cuit = st.text_input("CLIENTE A FACTURAR Y CUIT", key="ba_cliente_cuit")
                    ba_ref_barbuss = st.text_input("REFERENCIA BARBUSS", key="ba_ref_barbuss")
                    ba_ref_cliente = st.text_input("REFERENCIA DEL CLIENTE", key="ba_ref_cliente")
                    ba_servicio = st.selectbox("SERVICIO A FACTURAR", BA_SERVICIOS, key="ba_servicio")
                with b2:
                    ba_monto_rec = st.text_input("MONTO RECUPERADO ARS (SOLO RECOVERY)", key="ba_monto_rec")
                    ba_monto_fact = st.text_input("MONTO A FACTURAR", key="ba_monto_fact")
                    ba_monto_gastos = st.text_input("DE SER NECESARIO AGREGAR MONTO DE GASTOS PARA EMITIR EN LA MISMA FACTURA", key="ba_monto_gastos")
            else:
                st.markdown("### NOTA DE CRÉDITO Details")
                cn_b1, cn_b2 = st.columns(2)
                with cn_b1:
                    ba_cliente_cuit = st.text_input("CLIENTE A FACTURAR Y CUIT", key="ba_cn_cliente_cuit")
                    ba_ref_barbuss = st.text_input("REFERENCIA BARBUSS", key="ba_cn_ref_barbuss")
                    ba_ref_cliente = st.text_input("REFERENCIA DEL CLIENTE", key="ba_cn_ref_cliente")
                    ba_servicio = st.selectbox("SERVICIO FACTURADO ORIGINALMENTE", BA_SERVICIOS, key="ba_cn_servicio")
                with cn_b2:
                    ba_caso_anular = st.text_input("FACTURA QUE ANULA", key="ba_cn_cancels")
                    ba_cn_reason = st.selectbox("RAZÓN:", ["INCORRECT ORDER", "CLIENT REQUEST", "BARBUSS REFERENCE", "OTHER"], key="ba_cn_reason")
                ba_caso_anular_comments = st.text_area("COMENTARIOS", key="ba_cn_comments")

            st.divider()
            ba_attachments = st.file_uploader(
                "Attach files (optional)",
                type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="ba_attachment", accept_multiple_files=True
            )

            if st.form_submit_button("Submit Request", type="primary"):
                ensure_ba_tables()
                conn = get_connection()
                if conn:
                    cur = conn.cursor()
                    try:
                        if ba_tipo_pedido == "Factura":
                            cur.execute("""
                                INSERT INTO ba_invoice_requests (
                                    request_user, tipo_pedido, cliente_cuit, referencia_barbuss,
                                    referencia_cliente, servicio_facturar, monto_recuperado_ars,
                                    monto_facturar, monto_gastos, caso_factura_anular
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                RETURNING id
                            """, (
                                current_user, ba_tipo_pedido, ba_cliente_cuit, ba_ref_barbuss,
                                ba_ref_cliente, ba_servicio, ba_monto_rec,
                                ba_monto_fact, ba_monto_gastos, None
                            ))
                        else:
                            cur.execute("""
                                INSERT INTO ba_invoice_requests (
                                    request_user, tipo_pedido, cliente_cuit, referencia_barbuss,
                                    referencia_cliente, servicio_facturar, caso_factura_anular,
                                    credit_note_reason, comments
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                                RETURNING id
                            """, (
                                current_user, ba_tipo_pedido, ba_cliente_cuit, ba_ref_barbuss,
                                ba_ref_cliente, ba_servicio, ba_caso_anular,
                                ba_cn_reason, ba_caso_anular_comments
                            ))
                        new_id = cur.fetchone()[0]

                        odoo_attachments = []
                        for uploaded_file in (ba_attachments or []):
                            file_bytes = uploaded_file.read()
                            odoo_attachments.append((uploaded_file.name, file_bytes))
                            cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM ba_invoice_attachments")
                            next_att_num = cur.fetchone()[0]
                            cur.execute("""
                                INSERT INTO ba_invoice_attachments (ba_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                VALUES (%s, %s, %s, %s)
                            """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))

                        conn.commit()
                        st.success(f"Record saved!{f' ({len(ba_attachments)} file(s) attached)' if ba_attachments else ''}")
                        if ba_tipo_pedido == "Factura":
                            request_data = {
                                'request_date': 'N/A',
                                'our_ref': ba_ref_barbuss,
                                'your_ref': ba_ref_cliente,
                                'invoice_to': ba_cliente_cuit,
                                'send_to': 'N/A',
                                'recovery_group': 'BA',
                                'service_type': ba_tipo_pedido,
                                'recovered_amount': ba_monto_rec,
                                'monto_facturar': ba_monto_fact,
                                'currency': 'ARS',
                                'comments': '',
                                'servicio_facturar': ba_servicio,
                            }
                        else:
                            request_data = {
                                'request_date': 'N/A',
                                'our_ref': ba_ref_barbuss,
                                'your_ref': ba_ref_cliente,
                                'invoice_to': ba_cliente_cuit,
                                'send_to': 'N/A',
                                'recovery_group': 'BA',
                                'service_type': ba_tipo_pedido,
                                'currency': 'ARS',
                                'cancels_invoice': ba_caso_anular,
                                'credit_note_reason': ba_cn_reason,
                                'comments': ba_caso_anular_comments,
                                'servicio_facturar': ba_servicio,
                            }
                        send_invoice_request_confirmation(current_user, request_data)

                        # Push draft invoice to Odoo
                        odoo_move_id = push_invoice_to_odoo("ba", request_data, new_id, attachments=odoo_attachments)
                        if odoo_move_id:
                            cur.execute("UPDATE ba_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                            conn.commit()

                        if 'df_ba_view' in st.session_state:
                            del st.session_state['df_ba_view']
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

    elif form_type == "LIQUIDADORES":
      with st.expander("Manual Entry Form - LIQUIDADORES", expanded=False):
        LIQ_SOLICITANTES = [
            "Álvaro Núñez", "Camila Narr", "Salvador Tobar",
            "Sergio Castro", "Lucy Besser", "Elizabeth Nieto",
            "Sebastián Quiroz", "Other"
        ]

        liq_solicitante_sel = st.selectbox("NOMBRE DEL SOLICITANTE", LIQ_SOLICITANTES, key="liq_solicitante_sel")
        if liq_solicitante_sel == "Other":
            liq_solicitante_other = st.text_input("Specify name", key="liq_solicitante_other")
        else:
            liq_solicitante_other = ""

        liq_tipo_doc = st.radio(
            "TIPO DE DOCUMENTO SOLICITADO",
            ["Factura", "Nota de crédito"],
            horizontal=True,
            key="liq_tipo_doc_radio"
        )

        with st.form("invoice_form_liq", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown("##### LIQUIDADORES Invoice Request")

            l1, l2 = st.columns(2)
            with l1:
                liq_email = st.text_input("EMAIL", key="liq_email")
                liq_fecha = st.date_input("FECHA", value=None, key="liq_fecha")
                liq_cliente = st.text_input("CLIENTE", key="liq_cliente")
                liq_scl_ref = st.text_input("SCL", placeholder="SCL-xxxxxx-xxx", key="liq_scl_ref")
            with l2:
                liq_siniestro = st.text_input("NÚMERO DE SINIESTRO", key="liq_siniestro")
                liq_poliza = st.text_input("NÚMERO DE PÓLIZA", key="liq_poliza")
                liq_contacto = st.text_input("CONTACTO CÍA. DE SEGUROS", placeholder="Nombre + correo", key="liq_contacto")
                liq_monto_uf = st.number_input("MONTO HONORARIOS (UF CON DECIMAL)", format="%.4f", key="liq_monto_uf")

            liq_factura_anula = ""
            if liq_tipo_doc == "Nota de crédito":
                liq_factura_anula = st.text_input("NÚMERO DE FACTURA QUE SE ANULA", key="liq_factura_anula")

            st.divider()
            liq_attachments = st.file_uploader(
                "Documentos adjuntos (opcional)",
                type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="liq_attachment", accept_multiple_files=True
            )

            if st.form_submit_button("Submit Request", type="primary"):
                ensure_liquidadores_tables()
                conn = get_connection()
                if conn:
                    cur = conn.cursor()
                    try:
                        cur.execute("""
                            INSERT INTO liq_invoice_requests (
                                request_user, email, fecha, tipo_documento,
                                factura_que_anula, nombre_solicitante, cliente,
                                scl_ref, numero_siniestro, numero_poliza,
                                contacto_cia_seguros, monto_honorarios_uf
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            RETURNING id
                        """, (
                            current_user, liq_email, liq_fecha, liq_tipo_doc,
                            liq_factura_anula if liq_factura_anula else None,
                            liq_solicitante_other if liq_solicitante_sel == "Other" else liq_solicitante_sel, liq_cliente,
                            liq_scl_ref, liq_siniestro, liq_poliza,
                            liq_contacto, safe_cast(liq_monto_uf)
                        ))
                        new_id = cur.fetchone()[0]

                        odoo_attachments = []
                        for uploaded_file in (liq_attachments or []):
                            file_bytes = uploaded_file.read()
                            odoo_attachments.append((uploaded_file.name, file_bytes))
                            cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM liq_invoice_attachments")
                            next_att_num = cur.fetchone()[0]
                            cur.execute("""
                                INSERT INTO liq_invoice_attachments (liq_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                VALUES (%s, %s, %s, %s)
                            """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))

                        conn.commit()
                        st.success(f"Record saved!{f' ({len(liq_attachments)} file(s) attached)' if liq_attachments else ''}")

                        request_data = {
                            'request_date': str(liq_fecha) if liq_fecha else 'N/A',
                            'our_ref': liq_siniestro,
                            'scl_ref': liq_scl_ref,
                            'invoice_to': liq_cliente,
                            'send_to': liq_contacto,
                            'recovery_group': 'LIQUIDADORES',
                            'service_type': liq_tipo_doc,
                            'currency': 'UF',
                            'recovered_amount': f"{liq_monto_uf:,.4f}" if liq_monto_uf else 'N/A',
                            'comments': ''
                        }
                        send_invoice_request_confirmation(current_user, request_data)

                        # Push draft invoice to Odoo
                        odoo_move_id = push_invoice_to_odoo("liq", request_data, new_id, attachments=odoo_attachments)
                        if odoo_move_id:
                            cur.execute("UPDATE liq_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                            conn.commit()

                        if 'df_liq_view' in st.session_state:
                            del st.session_state['df_liq_view']
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

    elif False:  # Suite form disabled for prod — restore: change to `elif form_type == "Suite":` and add "Suite" back to selectbox
      with st.expander("Manual Entry Form - Suite", expanded=False):

        # OUR REFERENCE + Import button live OUTSIDE the form so the button can
        # trigger a data fetch without submitting the whole form.
        _ref_col, _btn_col = st.columns([4, 1])
        with _ref_col:
            suite_our_ref = st.text_input(
                "OUR REFERENCE",
                key="suite_our_ref",
                placeholder="Type a reference, then click Import to pre-fill"
            )
        with _btn_col:
            st.markdown("<br>", unsafe_allow_html=True)
            _import_clicked = st.button("⬇️ Import", key="suite_import_btn", help="Look up this reference in Suite CRM data")

        if _import_clicked:
            if suite_our_ref and suite_our_ref.strip():
                ensure_suite_lander_table()
                _imp_row = fetch_suite_lander_data(suite_our_ref.strip())
                if _imp_row:
                    _CURR_OPTS = ["USD", "EUR", "GBP", "ARS", "CLP", "COP", "BRL", "MXN", "ZAR", "OTHER"]
                    _imp_currency = (_imp_row.get('currency') or 'USD').strip()
                    st.session_state['suite_your_ref']     = _imp_row.get('your_ref') or ''
                    st.session_state['suite_client']       = _imp_row.get('client') or ''
                    st.session_state['suite_send_to']      = _imp_row.get('send_invoice_to') or ''
                    st.session_state['suite_rec_group']    = _imp_row.get('recovery_group') or ''
                    st.session_state['suite_service_type'] = _imp_row.get('service_type') or ''
                    st.session_state['suite_currency']     = _imp_currency if _imp_currency in _CURR_OPTS else 'OTHER'
                    st.session_state['suite_recovered_amt']= float(_imp_row.get('recovered_amount') or 0.0)
                    st.session_state['suite_received_amt'] = float(_imp_row.get('received_amount') or 0.0)
                    st.session_state['suite_credited_in']  = _imp_row.get('credited_in') or ''
                    st.session_state['suite_barbuss_fees'] = float(_imp_row.get('barbuss_fees') or 0.0)
                    st.session_state['suite_assured']      = _imp_row.get('assured') or ''
                    st.session_state['suite_payer']        = _imp_row.get('payer') or ''
                    st.session_state['suite_transfer_to']  = _imp_row.get('transfer_to') or ''
                    st.session_state['suite_conditions']   = _imp_row.get('specify_conditions') or ''
                    st.session_state['suite_comments']     = _imp_row.get('comments') or ''
                    for _sk, _dk in [('suite_date', 'request_date'), ('suite_received_on', 'received_on')]:
                        import datetime as _dt
                        _d = _imp_row.get(_dk)
                        if _d is not None:
                            if isinstance(_d, str):
                                try:
                                    _d = _dt.date.fromisoformat(_d)
                                except ValueError:
                                    _d = None
                            st.session_state[_sk] = _d
                    st.session_state['_suite_imported_ref'] = suite_our_ref.strip()
                    st.toast(f"Data imported for '{suite_our_ref.strip()}'", icon="✅")
                else:
                    st.toast(f"No record found in Suite CRM for '{suite_our_ref.strip()}'", icon="⚠️")
            else:
                st.toast("Enter an Our Reference first.", icon="ℹ️")

        if st.session_state.get('_suite_imported_ref'):
            st.info(f"Form pre-filled from Suite CRM · ref: **{st.session_state['_suite_imported_ref']}**")

        with st.form("invoice_form_suite", clear_on_submit=True):
            st.info(f"Submitting as: **{current_user}**")
            st.markdown("##### Suite Invoice Request")
            s1, s2 = st.columns(2)
            with s1:
                suite_date = st.date_input("REQUEST DATE", value=None, key="suite_date")
                suite_your_ref = st.text_input("YOUR REFERENCE", key="suite_your_ref")
                suite_client = st.text_input("CLIENT", key="suite_client")
                suite_send_to = st.text_input("SEND INVOICE TO", key="suite_send_to")
                suite_rec_group = st.text_input("RECOVERY GROUP", key="suite_rec_group")
                suite_service_type = st.text_input("SERVICE TYPE", key="suite_service_type")
                suite_currency = st.selectbox("CURRENCY", ["USD", "EUR", "GBP", "ARS", "CLP", "COP", "BRL", "MXN", "ZAR", "OTHER"], key="suite_currency")
                suite_recovered_amt = st.number_input("RECOVERED AMOUNT", format="%.2f", key="suite_recovered_amt")
                suite_received_amt = st.number_input("RECEIVED AMOUNT", format="%.2f", key="suite_received_amt")
            with s2:
                suite_received_on = st.date_input("RECEIVED ON", value=None, key="suite_received_on")
                suite_credited_in = st.text_input("CREDITED IN", key="suite_credited_in")
                suite_barbuss_fees = st.number_input("BARBUSS FEES", format="%.2f", key="suite_barbuss_fees")
                suite_assured = st.text_input("ASSURED", key="suite_assured")
                suite_payer = st.text_input("PAYER", key="suite_payer")
                suite_transfer_to = st.text_input("TRANSFER TO", key="suite_transfer_to")
                suite_conditions = st.text_area("SPECIFY CONDITIONS", key="suite_conditions", height=100)
                suite_comments = st.text_area("COMMENTS", key="suite_comments", height=100)

            st.divider()
            suite_attachments = st.file_uploader(
                "Attach files (optional)",
                type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="suite_attachment", accept_multiple_files=True
            )

            if st.form_submit_button("Submit Request", type="primary"):
                ensure_suite_tables()
                # our_ref comes from the widget defined outside this form
                _suite_our_ref_val = st.session_state.get('suite_our_ref', '')
                conn = get_connection()
                if conn:
                    cur = conn.cursor()
                    try:
                        cur.execute("""
                            INSERT INTO suite_invoice_requests (
                                request_user, request_date, our_ref, your_ref, client,
                                send_invoice_to, recovery_group, service_type, currency,
                                recovered_amount, received_amount, received_on, credited_in,
                                barbuss_fees, assured, payer, transfer_to,
                                specify_conditions, comments
                            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                            RETURNING id
                        """, (
                            current_user, suite_date, _suite_our_ref_val, suite_your_ref, suite_client,
                            suite_send_to, suite_rec_group, suite_service_type, suite_currency,
                            safe_cast(suite_recovered_amt), safe_cast(suite_received_amt),
                            suite_received_on, suite_credited_in,
                            safe_cast(suite_barbuss_fees), suite_assured, suite_payer, suite_transfer_to,
                            suite_conditions if suite_conditions else None,
                            suite_comments if suite_comments else None
                        ))
                        new_id = cur.fetchone()[0]
                        for uploaded_file in (suite_attachments or []):
                            file_bytes = uploaded_file.read()
                            cur.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM suite_invoice_attachments")
                            next_att_num = cur.fetchone()[0]
                            cur.execute("""
                                INSERT INTO suite_invoice_attachments (suite_invoice_request_id, attachment_number, attachment_name, attachment_data)
                                VALUES (%s, %s, %s, %s)
                            """, (new_id, next_att_num, uploaded_file.name, psycopg2.Binary(file_bytes)))
                        conn.commit()
                        st.success(f"Record saved!{f' ({len(suite_attachments)} file(s) attached)' if suite_attachments else ''}")
                        request_data = {
                            'request_date': str(suite_date) if suite_date else 'N/A',
                            'our_ref': _suite_our_ref_val,
                            'your_ref': suite_your_ref,
                            'invoice_to': suite_client,
                            'send_to': suite_send_to,
                            'recovery_group': suite_rec_group,
                            'service_type': suite_service_type,
                            'currency': suite_currency,
                            'recovered_amount': f"{suite_recovered_amt:,.2f}" if suite_recovered_amt else 'N/A',
                            'received_amount': f"{suite_received_amt:,.2f}" if suite_received_amt else 'N/A',
                            'received_on': str(suite_received_on) if suite_received_on else 'N/A',
                            'credited_in': suite_credited_in,
                            'barbuss_fees': f"{suite_barbuss_fees:,.2f}" if suite_barbuss_fees else 'N/A',
                            'assured': suite_assured,
                            'payer': suite_payer,
                            'transfer_to': suite_transfer_to,
                            'comments': suite_comments or ''
                        }
                        try:
                            send_invoice_request_confirmation(current_user, request_data)
                        except Exception as email_err:
                            st.toast(f"Email notification failed: {email_err}", icon="⚠️")

                        # Push draft invoice to Odoo — entity resolved from recovery_group
                        _suite_odoo_key = SUITE_RECOVERY_GROUP_MAP.get(suite_rec_group.strip().lower())
                        if _suite_odoo_key:
                            try:
                                odoo_move_id = push_invoice_to_odoo(_suite_odoo_key, request_data, new_id)
                                if odoo_move_id:
                                    cur.execute("UPDATE suite_invoice_requests SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
                                    conn.commit()
                            except Exception as _odoo_err:
                                st.toast(f"Odoo push failed: {_odoo_err}", icon="⚠️")
                        else:
                            st.toast(f"Odoo skip: recovery group '{suite_rec_group}' has no entity mapping.", icon="ℹ️")

                        st.session_state.pop('_suite_imported_ref', None)
                        if 'df_suite_view' in st.session_state:
                            del st.session_state['df_suite_view']
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

    # --- BULK UPLOAD (Global only) ---
    if form_type == "Global - UK - South Africa":
        with st.expander("Bulk Upload (New Requests)", expanded=False):
            # Template download button
            col_upload_inv, col_template_inv = st.columns([3, 1])
            with col_template_inv:
                # Create template DataFrame with all required and optional columns
                template_inv_df = pd.DataFrame({
                    'USER': ['user@barbuss.com', 'user@barbuss.com'],
                    'DATE': ['30/03/2026', '31/03/2026'],
                    'INVOICE TO THE NAME OF': ['Company ABC (Buenos Aires)', 'Company XYZ (Santiago)'],
                    'SEND INVOICE TO': ['finance@companyabc.com', 'billing@companyxyz.com'],
                    'O/REF:': ['BA-123456', 'SCL-654321'],
                    'RECOVERY GROUP': ['BA', 'SCL'],
                    'Y/REF:': ['CLIENT-REF-001', 'CLIENT-REF-002'],
                    'WHICH SERVICE ARE WE BILLING': ['RECOVERY', 'RECOVERY'],
                    'ASSURED:': ['Assured Company Name', 'Another Assured'],
                    'TYPE:': ['Type of claim', 'Type of claim'],
                    'RECOVERED AMOUNT': [10000.00, 15000.00],
                    'RECEIVED AMOUNT': [9500.00, 14500.00],
                    'RECEIVED ON': ['25/03/2026', '28/03/2026'],
                    'CREDITED IN': ['VNB (USD)', 'KBC (EUR)'],
                    'PAYER': ['Payer Name', 'Another Payer'],
                    'FUNDS MUST BE TRANSFERRED TO': ['Client Account Details', 'Client Bank Info'],
                    'COMMENTS': ['Additional comments here', 'More comments'],
                    'BANKING DETAILS': ['', ''],
                    'CLIENT CONFIRMATION': ['', ''],
                    'TYPE OF SERVICE': ['', ''],
                    'BARBUSS FEES': [500.00, 750.00],
                    'SURVEYOR FEES': [0, 0],
                    'ADJUSTMENT FEES': [0, 0],
                    'SURVEYOR INVOICE': ['', ''],
                    'TPE': ['NO', 'NO'],
                    'TPE AMOUNT': [0, 0],
                    'INVOICE / RECEIPT': ['', ''],
                    'DOES THE INVOICE CARRY ANY SPECIAL CONDITIONS, WHETHER SPECIAL RATE, INVOICE LEGEND OR ANYOTHER IMPORTANT CONSIDERATIONS?': ['', ''],
                    'PLEASE SPECIFY AND SEND AN EMAIL WITH ALL CONSIDERATIONS EXPLAINED': ['', ''],
                    "CLIENT'S APPROVAL BY WRITTEN": ['', ''],
                    'INVOICE N°': [0, 0],
                    'CREDIT NOTE N°': [0, 0],
                    'FINAL INVOICE N°': [0, 0],
                    'GENERAL COMMENTS': ['', '']
                })
                
                # Convert to Excel in memory
                from io import BytesIO
                buffer_inv = BytesIO()
                with pd.ExcelWriter(buffer_inv, engine='openpyxl') as writer:
                    template_inv_df.to_excel(writer, index=False, sheet_name='Invoice Requests')
                buffer_inv.seek(0)
                
                st.download_button(
                    label="📥 Download Template",
                    data=buffer_inv,
                    file_name="invoice_requests_template.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    help="Download an Excel template with all required headers for bulk invoice request upload"
                )
        
        with col_upload_inv:
            bulk_file_inv = st.file_uploader("Upload Excel", type=["xlsx", "xls"], key="bulk_v_rbac")
        if bulk_file_inv:
            try:
                # Read Excel without parsing dates to prevent ambiguous conversion
                if bulk_file_inv.name.endswith('.xlsx'):
                    df_bulk_inv = pd.read_excel(bulk_file_inv, engine='openpyxl', converters={'DATE': str, 'RECEIVED ON': str})
                else:
                    df_bulk_inv = pd.read_excel(bulk_file_inv, engine='xlrd', converters={'DATE': str, 'RECEIVED ON': str})
                df_bulk_inv.columns = [str(c).strip().upper() for c in df_bulk_inv.columns]
                st.dataframe(df_bulk_inv.head(5), use_container_width=True)

                if st.button("Confirm Bulk Import", key="confirm_bulk_inv"):
                    conn = get_connection()
                    if conn:
                        cur = conn.cursor()
                        try:
                            data_to_insert = []
                            skipped_rows = 0
                            for idx, row in df_bulk_inv.iterrows():
                                # Validate required fields
                                user_val = str(row.get('USER', '')).strip()
                                invoice_to = str(row.get('INVOICE TO THE NAME OF', '')).strip()
                                send_to = str(row.get('SEND INVOICE TO', '')).strip()
                                our_ref = str(row.get('O/REF:', '')).strip()
                                
                                # Skip row if any required field is missing
                                if not user_val or not invoice_to or not send_to or not our_ref:
                                    skipped_rows += 1
                                    continue
                                
                                # Parse DATE with multiple format attempts
                                raw_date = row.get('DATE')
                                parsed_date = None
                                if pd.notnull(raw_date):
                                    # Try DD/MM/YYYY format first
                                    parsed_date = pd.to_datetime(raw_date, format='%d/%m/%Y', errors='coerce')
                                    if pd.isnull(parsed_date):
                                        # Try with dayfirst=True as fallback
                                        parsed_date = pd.to_datetime(raw_date, dayfirst=True, errors='coerce')
                                final_date = parsed_date.date() if pd.notnull(parsed_date) else None
                                
                                # Skip if DATE is missing
                                if not final_date:
                                    skipped_rows += 1
                                    continue
                                
                                # Parse RECEIVED ON with multiple format attempts
                                raw_received = row.get('RECEIVED ON')
                                parsed_received_on = None
                                if pd.notnull(raw_received):
                                    parsed_received_on = pd.to_datetime(raw_received, format='%d/%m/%Y', errors='coerce')
                                    if pd.isnull(parsed_received_on):
                                        parsed_received_on = pd.to_datetime(raw_received, dayfirst=True, errors='coerce')
                                final_received_on = parsed_received_on.date() if pd.notnull(parsed_received_on) else None
                                
                                data_to_insert.append((
                                    str(row.get('REQUESTED', ''))[:250],
                                    user_val,  # Use the USER value from Excel
                                    final_date,
                                    str(row.get('INVOICE TO THE NAME OF', ''))[:500],
                                    str(row.get('SEND INVOICE TO', ''))[:500],
                                    str(row.get('O/REF:', '')).strip().upper()[:250],
                                    str(row.get('RECOVERY GROUP', ''))[:250],
                                    str(row.get('Y/REF:', '')).strip().upper()[:250],
                                    str(row.get('WHICH SERVICE ARE WE BILLING', ''))[:250],
                                    str(row.get('ASSURED:', ''))[:500],
                                    str(row.get('TYPE:', ''))[:250],
                                    safe_cast(clean_numeric(row.get('RECOVERED AMOUNT'))),
                                    safe_cast(clean_numeric(row.get('RECEIVED AMOUNT'))),
                                    final_received_on,
                                    str(row.get('CREDITED IN', ''))[:250],
                                    str(row.get('PAYER', ''))[:500],
                                    str(row.get('FUNDS MUST BE TRANSFERRED TO', ''))[:500],
                                    str(row.get('COMMENTS', ''))[:1000],
                                    str(row.get('BANKING DETAILS', ''))[:1000],
                                    str(row.get('CLIENT CONFIRMATION', ''))[:250],
                                    str(row.get('TYPE OF SERVICE', ''))[:250],
                                    safe_cast(clean_numeric(row.get('BARBUSS FEES'))),
                                    safe_cast(clean_numeric(row.get('SURVEYOR FEES'))),
                                    safe_cast(clean_numeric(row.get('ADJUSTMENT FEES'))),
                                    str(row.get('SURVEYOR INVOICE', ''))[:250],
                                    str(row.get('TPE', ''))[:250],
                                    safe_cast(clean_numeric(row.get('TPE AMOUNT'))),
                                    str(row.get('INVOICE / RECEIPT', ''))[:250],
                                    str(row.get('DOES THE INVOICE CARRY ANY SPECIAL CONDITIONS, WHETHER SPECIAL RATE, INVOICE LEGEND OR ANYOTHER IMPORTANT CONSIDERATIONS?', ''))[:250],
                                    str(row.get('PLEASE SPECIFY AND SEND AN EMAIL WITH ALL CONSIDERATIONS EXPLAINED', ''))[:1000],
                                    str(row.get("CLIENT'S APPROVAL BY WRITTEN", ''))[:250],
                                    safe_cast(clean_numeric(row.get('INVOICE N°'))),
                                    str(row.get('CREDIT NOTE N°', '')).strip() or None,
                                    safe_cast(clean_numeric(row.get('FINAL INVOICE N°'))),
                                    str(row.get('GENERAL COMMENTS', str(row.get('COMMENTS', ''))))[:1000],
                                    user_val,  # Use the USER value from Excel for request_user
                                ))
                            if data_to_insert:
                                execute_values(cur, """
                                    INSERT INTO invoice_requests (
                                        requested, user_name, request_date, invoice_to_name, send_invoice_to,
                                        our_ref, recovery_group, your_ref, service_billed, assured_name,
                                        type_claim, recovered_amount, received_amount, received_on, credited_in,
                                        payer_name, transfer_to_account, comments, banking_details, client_confirmation,
                                        type_of_service, barbuss_fees, surveyor_fees, adjustment_fees, surveyor_invoice,
                                        tpe, tpe_amount, invoice_receipt, special_conditions, special_conditions_details,
                                        approval_written, invoice_number, credit_note_number, final_invoice_number,
                                        general_comments, request_user
                                    ) VALUES %s
                                """, data_to_insert)
                                conn.commit()
                                success_msg = f"✅ Successfully imported {len(data_to_insert)} records!"
                                if skipped_rows > 0:
                                    success_msg += f" (Skipped {skipped_rows} rows with missing required fields)"
                                st.success(success_msg)
                            else:
                                st.warning(f"⚠️ No valid rows to import. All {skipped_rows} rows were missing required fields (USER, DATE, INVOICE TO THE NAME OF, SEND INVOICE TO, or O/REF)")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Import Error: {e}")
                        finally:
                            cur.close()
                            conn.close()
            except Exception as e:
                st.error(f"File Read Error: {e}")

    # --- SEARCH & HISTORY ---
    st.divider()

    if form_type == "SCL":
        ensure_scl_tables()
        st.markdown("### SCL Invoice History")
        _scl_sync_msg = st.session_state.pop('_scl_sync_msg', None)
        if _scl_sync_msg:
            getattr(st, _scl_sync_msg[0])(_scl_sync_msg[1])
        scl_search_q = st.text_input("Search SCL Requests", placeholder="Search by client, siniestro, SCL ref...", key="scl_search_q")
        scl_current_search = scl_search_q.strip() if scl_search_q else ""

        # --- Data fetching & processing ---
        if ('df_scl_view' not in st.session_state or
            st.session_state.get('scl_last_search') != scl_current_search):
            df_scl_fresh = search_scl_invoice_requests(scl_current_search if scl_current_search else None)
            if df_scl_fresh is not None and not df_scl_fresh.empty:
                if 'factura' in df_scl_fresh.columns:
                    df_scl_fresh['factura'] = df_scl_fresh['factura'].apply(
                        lambda x: str(int(x)) if pd.notna(x) and str(x).strip() not in ('', 'nan') and str(x).replace('.', '', 1).isdigit() else (str(x).strip() if pd.notna(x) else '')
                    )
                def scl_calculate_status(row):
                    cn_num = row.get('nota_de_credito')
                    if pd.notna(cn_num) and str(cn_num).strip() != '' and str(cn_num).strip() != '0':
                        return '🔴 CN Done'
                    inv_num = row.get('factura')
                    if pd.isna(inv_num) or str(inv_num).strip() in ('', '0'):
                        return '⚪ Pending'
                    else:
                        return '🟢 Invoiced'
                df_scl_fresh['Status'] = df_scl_fresh.apply(scl_calculate_status, axis=1)
                df_scl_fresh['has_attachment'] = df_scl_fresh['attachment_count'].apply(lambda x: '📎' if x > 0 else '')
                df_scl_fresh = df_scl_fresh.drop(columns=['attachment_count'], errors='ignore')
                df_scl_fresh['Select'] = False
                cols_scl = df_scl_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols_scl:
                        cols_scl.remove(_c)
                df_scl_fresh = df_scl_fresh[['Select', 'Status', 'has_attachment'] + cols_scl]
            st.session_state['df_scl_view'] = df_scl_fresh
            st.session_state['scl_last_search'] = scl_current_search

        # --- Display ---
        df_scl_view = st.session_state.get('df_scl_view')
        if df_scl_view is not None and 'factura' in df_scl_view.columns and df_scl_view['factura'].dtype != object:
            df_scl_view['factura'] = df_scl_view['factura'].apply(
                lambda x: str(int(x)) if pd.notna(x) and str(x).strip() not in ('', 'nan') and str(x).replace('.', '', 1).isdigit() else (str(x).strip() if pd.notna(x) else '')
            )
            st.session_state['df_scl_view'] = df_scl_view
        SCL_NON_DB_COLUMNS = {'has_attachment', 'Select', 'Status'}

        @st.fragment
        def _scl_editor_fragment():
            if user_role == "ADMIN":
                scl_disabled_cols = ["id", "request_user", "created_at", "Status"]
            else:
                scl_editable = {"comments", "entro_el_recupero"}
                scl_disabled_cols = [c for c in df_scl_view.columns if c not in scl_editable and c not in SCL_NON_DB_COLUMNS]

            edited_scl_df = st.data_editor(
                df_scl_view,
                column_config={
                    "id": None,
                    "created_at": st.column_config.DatetimeColumn("Created At", format="DD/MM/YYYY HH:mm"),
                    "request_user": "Email",
                    "fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY"),
                    "tipo_documento": "Tipo Documento",
                    "cliente": "Cliente",
                    "contacto_email": "Contacto + Email",
                    "numero_siniestro": "N° Siniestro",
                    "scl_ref": "SCL Ref",
                    "monto_recuperado": st.column_config.NumberColumn("Monto Recuperado", format="%.2f"),
                    "moneda": "Moneda",
                    "gastos_terceros": st.column_config.NumberColumn("Gastos Terceros", format="%.2f"),
                    "factura": st.column_config.TextColumn("Factura"),
                    "nota_de_credito": st.column_config.TextColumn("Nota de Credito"),
                    "odoo_invoice_number": None,
                    "comments": "Comments",
                    "entro_el_recupero": st.column_config.SelectboxColumn("¿El recupero ingresó a nuestra cuenta?:", options=["SI", "NO"]),
                    "has_attachment": st.column_config.TextColumn("📎", disabled=True, width="small"),
                    "Select": st.column_config.CheckboxColumn("Select", default=False),
                },
                disabled=scl_disabled_cols,
                use_container_width=True,
                hide_index=True,
                key="scl_history_editor"
            )

            # --- SCL inline edits ---
            scl_state = st.session_state.get("scl_history_editor", {})
            scl_edits = scl_state.get("edited_rows", {})
            if scl_edits and any(c not in SCL_NON_DB_COLUMNS for ch in scl_edits.values() for c in ch) and scl_edits != st.session_state.get('_scl_last_processed_edits'):
                st.session_state['_scl_last_processed_edits'] = dict(scl_edits)
                if 'df_scl_view' in st.session_state:
                    del st.session_state['df_scl_view']
                conn = get_connection()
                cur = conn.cursor()
                try:
                    for row_idx, changes in scl_edits.items():
                        original_row = df_scl_view.iloc[row_idx]
                        row_id = original_row["id"]

                        if 'factura' in changes:
                            old_inv = original_row.get('factura')
                            new_inv = changes['factura']
                            old_empty = pd.isna(old_inv) or str(old_inv).strip() in ('', '0')
                            new_set = new_inv and str(new_inv).strip() not in ('', '0')
                            if old_empty and new_set:
                                req_user = original_row.get('request_user')
                                scl_ref = original_row.get('scl_ref', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_invoice_ready_notification(req_user, new_inv, scl_ref, cliente)

                        if 'nota_de_credito' in changes:
                            old_cn = original_row.get('nota_de_credito')
                            new_cn = changes['nota_de_credito']
                            if (pd.isna(old_cn) or str(old_cn).strip() in ('', '0')) and new_cn and str(new_cn).strip() not in ('', '0'):
                                req_user = original_row.get('request_user')
                                scl_ref = original_row.get('scl_ref', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_credit_note_ready_notification(req_user, new_cn, scl_ref, cliente)
                        for col, val in changes.items():
                            if col in SCL_NON_DB_COLUMNS:
                                continue
                            old_val = original_row[col]
                            if col == 'factura':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            elif col == 'nota_de_credito':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            log_audit("scl_invoice_requests", col, row_id, old_val, val)
                            cur.execute(f"UPDATE scl_invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                    conn.commit()
                    st.toast("Changes saved automatically!", icon="✅")
                    pass  # No rerun needed
                except Exception as e:
                    st.error(f"Update Error: {e}")
                finally:
                    cur.close()
                    conn.close()

            # --- SCL download attachments ---
            st.divider()
            st.markdown("#### 📎 Download SCL Attachments")
            import zipfile as _zipfile_scl, io as _io_scl
            _sel_scl = edited_scl_df[edited_scl_df['Select'] == True] if 'Select' in edited_scl_df.columns else pd.DataFrame()
            _sel_scl_ids = [int(r) for r in _sel_scl['id'].tolist()] if not _sel_scl.empty else []
            if st.button('📥 Download Attachments for Selected Rows', key='dl_scl_sel_btn', disabled=len(_sel_scl_ids) == 0):
                _conn_sz = get_connection()
                if _conn_sz:
                    try:
                        _cur_sz = _conn_sz.cursor()
                        _cur_sz.execute(
                            'SELECT sa.attachment_name, sa.attachment_data, sr.numero_siniestro '
                            'FROM scl_invoice_attachments sa '
                            'JOIN scl_invoice_requests sr ON sa.scl_invoice_request_id = sr.id '
                            'WHERE sr.id = ANY(%s) ORDER BY sr.numero_siniestro, sa.attachment_number',
                            (_sel_scl_ids,)
                        )
                        _rows_sz = _cur_sz.fetchall()
                        if _rows_sz:
                            _buf_s = _io_scl.BytesIO()
                            with _zipfile_scl.ZipFile(_buf_s, 'w', _zipfile_scl.ZIP_DEFLATED) as _zf_s:
                                for _an, _ad, _ref in _rows_sz:
                                    _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                    _zf_s.writestr(f'{_safe}/{_an}', bytes(_ad))
                            st.session_state['dl_scl_zip_bytes'] = _buf_s.getvalue()
                            st.session_state['dl_scl_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _sel_scl['numero_siniestro'].tolist()))) if not _sel_scl.empty else 'scl_attachments'
                            st.rerun()
                        else:
                            st.warning('No attachments found for selected rows.')
                        _cur_sz.close()
                    except Exception as _esz:
                        st.error(f'ZIP Error: {_esz}')
                    finally:
                        release_connection(_conn_sz)
            if st.session_state.get('dl_scl_zip_bytes'):
                _scl_zip_refs = st.session_state.get('dl_scl_zip_refs', 'scl_attachments')
                def _clear_scl_zip():
                    st.session_state.pop('dl_scl_zip_bytes', None)
                    st.session_state.pop('dl_scl_zip_refs', None)
                st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_scl_zip_bytes'], file_name=f'{_scl_zip_refs}.zip', mime='application/zip', key='dl_scl_zip_btn', on_click=_clear_scl_zip)

            # --- SCL upload attachments ---
            st.divider()
            st.markdown("#### 📤 Upload Attachments to Selected Rows")
            _scl_upload_files = st.file_uploader(
                "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="scl_upload_att", accept_multiple_files=True
            )
            if st.button('📤 Upload to Selected Rows', key='ul_scl_btn', disabled=len(_sel_scl_ids) == 0 or not _scl_upload_files):
                _conn_su = get_connection()
                if _conn_su:
                    try:
                        _cur_su = _conn_su.cursor()
                        _total = 0
                        for _rid in _sel_scl_ids:
                            for _uf in _scl_upload_files:
                                _uf.seek(0)
                                _cur_su.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM scl_invoice_attachments WHERE scl_invoice_request_id = %s", (_rid,))
                                _next_num = _cur_su.fetchone()[0]
                                _cur_su.execute(
                                    "INSERT INTO scl_invoice_attachments (scl_invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                    (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                                )
                                _total += 1
                        _conn_su.commit()
                        _cur_su.close()
                        st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_scl_ids)} row(s)")
                        st.rerun()
                    except Exception as _esu:
                        st.error(f'Upload Error: {_esu}')
                    finally:
                        release_connection(_conn_su)

        if get_odoo_client() is not None:
            _scl_sync_col1, _scl_sync_col2 = st.columns([1, 3])
            with _scl_sync_col1:
                _scl_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="scl_sync_days")
            with _scl_sync_col2:
                st.write("")
                st.write("")
                if st.button("🔄 Sync with Odoo", key="odoo_sync_scl"):
                    with st.spinner("Syncing…"):
                        _upd, _chk = sync_odoo_payment_status(
                            "scl_invoice_requests",
                            invoice_number_col="factura",
                            days=_scl_sync_days,
                            credit_note_col="nota_de_credito",
                            service_billed_col="tipo_documento",
                        )
                    st.session_state.pop('df_scl_view', None)
                    if _upd:
                        st.session_state['_scl_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                    elif _chk:
                        st.session_state['_scl_sync_msg'] = ('info', "All records are up to date.")
                    else:
                        st.session_state['_scl_sync_msg'] = ('info', "No Odoo-linked records found for SCL.")
                    st.rerun()
        if df_scl_view is not None and not df_scl_view.empty:
            _scl_editor_fragment()
        else:
            st.info("No SCL invoice requests found.")

    elif form_type == "AND":
        ensure_anr_tables()
        st.markdown("### AND Invoice History")
        _anr_sync_msg = st.session_state.pop('_anr_sync_msg', None)
        if _anr_sync_msg:
            getattr(st, _anr_sync_msg[0])(_anr_sync_msg[1])
        anr_search_q = st.text_input("Search AND Requests", placeholder="Search by client, reference, oponente...", key="anr_search_q")
        anr_current_search = anr_search_q.strip() if anr_search_q else ""

        # --- Data fetching & processing ---
        if ('df_anr_view' not in st.session_state or
            st.session_state.get('anr_last_search') != anr_current_search):
            df_anr_fresh = search_anr_invoice_requests(anr_current_search if anr_current_search else None)
            if df_anr_fresh is not None and not df_anr_fresh.empty:
                def anr_calculate_status(row):
                    cn_num = row.get('nota_de_credito')
                    if pd.notna(cn_num) and str(cn_num).strip() != '' and str(cn_num).strip() != '0':
                        return '🔴 CN Done'
                    inv_num = row.get('factura')
                    if pd.isna(inv_num) or (pd.notna(inv_num) and float(inv_num) == 0):
                        return '⚪ Pending'
                    else:
                        return '🟢 Invoiced'
                df_anr_fresh['Status'] = df_anr_fresh.apply(anr_calculate_status, axis=1)
                df_anr_fresh['has_attachment'] = df_anr_fresh['attachment_count'].apply(lambda x: '📎' if x > 0 else '')
                df_anr_fresh = df_anr_fresh.drop(columns=['attachment_count'], errors='ignore')
                df_anr_fresh['Select'] = False
                cols_anr = df_anr_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols_anr:
                        cols_anr.remove(_c)
                df_anr_fresh = df_anr_fresh[['Select', 'Status', 'has_attachment'] + cols_anr]
            st.session_state['df_anr_view'] = df_anr_fresh
            st.session_state['anr_last_search'] = anr_current_search

        # --- Display ---
        df_anr_view = st.session_state.get('df_anr_view')
        ANR_NON_DB_COLUMNS = {'has_attachment', 'Select', 'Status'}

        @st.fragment
        def _anr_editor_fragment():
            if user_role == "ADMIN":
                anr_disabled_cols = ["id", "request_user", "created_at", "Status"]
            else:
                anr_editable = {"comments"}
                anr_disabled_cols = [c for c in df_anr_view.columns if c not in anr_editable and c not in ANR_NON_DB_COLUMNS]

            edited_anr_df = st.data_editor(
                df_anr_view,
                column_config={
                    "id": None,
                    "created_at": st.column_config.DatetimeColumn("Created At", format="DD/MM/YYYY HH:mm"),
                    "request_user": "Email",
                    "tipo_solicitud": "Tipo Solicitud",
                    "cliente": "Cliente",
                    "nuestra_referencia": "Nuestra Referencia",
                    "referencia_cliente": "Referencia Cliente",
                    "oponente": "Oponente",
                    "honorarios_recupero": "Honorarios Recupero",
                    "honorarios_claims_coordination": "Honorarios Claims Coord.",
                    "servicios_liability": "Servicios Liability",
                    "observaciones": "Observaciones",
                    "incluye_gastos_terceros": "Incluye Gastos Terceros",
                    "cliente_tpe": "Cliente (TPE)",
                    "nuestra_referencia_tpe": "Nuestra Referencia (TPE)",
                    "referencia_cliente_tpe": "Referencia Cliente (TPE)",
                    "tipo_proceso": "Tipo Proceso",
                    "nombre_proveedor": "Nombre Proveedor",
                    "monto_adelanto": "Monto Adelanto",
                    "nombre_oponente": "Nombre Oponente",
                    "gasto_pagar_o_reintegrar": "Pagar/Reintegrar",
                    "comentarios_adicionales": "Comentarios Adicionales",
                    "factura": st.column_config.NumberColumn("Factura", format="%d"),
                    "nota_de_credito": st.column_config.TextColumn("Nota de Credito"),
                    "odoo_invoice_number": st.column_config.TextColumn("Odoo Invoice #", disabled=True),
                    "comments": "Comments",
                    "has_attachment": st.column_config.TextColumn("📎", disabled=True, width="small"),
                    "Select": st.column_config.CheckboxColumn("Select", default=False),
                },
                disabled=anr_disabled_cols,
                use_container_width=True,
                hide_index=True,
                key="anr_history_editor"
            )

            # --- ANR inline edits ---
            anr_state = st.session_state.get("anr_history_editor", {})
            anr_edits = anr_state.get("edited_rows", {})
            if anr_edits and any(c not in ANR_NON_DB_COLUMNS for ch in anr_edits.values() for c in ch) and anr_edits != st.session_state.get('_anr_last_processed_edits'):
                st.session_state['_anr_last_processed_edits'] = dict(anr_edits)
                if 'df_anr_view' in st.session_state:
                    del st.session_state['df_anr_view']
                conn = get_connection()
                cur = conn.cursor()
                try:
                    for row_idx, changes in anr_edits.items():
                        original_row = df_anr_view.iloc[row_idx]
                        row_id = original_row["id"]

                        if 'factura' in changes:
                            old_inv = original_row.get('factura')
                            new_inv = changes['factura']
                            if (pd.isna(old_inv) or old_inv == 0) and new_inv and new_inv != 0:
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('nuestra_referencia', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_invoice_ready_notification(req_user, new_inv, our_ref, cliente)

                        if 'nota_de_credito' in changes:
                            old_cn = original_row.get('nota_de_credito')
                            new_cn = changes['nota_de_credito']
                            if (pd.isna(old_cn) or str(old_cn).strip() in ('', '0')) and new_cn and str(new_cn).strip() not in ('', '0'):
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('nuestra_referencia', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_credit_note_ready_notification(req_user, new_cn, our_ref, cliente)

                        for col, val in changes.items():
                            if col in ANR_NON_DB_COLUMNS:
                                continue
                            old_val = original_row[col]
                            if col == 'factura':
                                if pd.isna(val) or val == '':
                                    val = None
                                else:
                                    try:
                                        val = int(float(val))
                                    except (ValueError, TypeError):
                                        val = None
                            elif col == 'nota_de_credito':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            log_audit("anr_invoice_requests", col, row_id, old_val, val)
                            cur.execute(f"UPDATE anr_invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                    conn.commit()
                    st.toast("Changes saved automatically!", icon="✅")
                    pass  # No rerun needed
                except Exception as e:
                    st.error(f"Update Error: {e}")
                finally:
                    cur.close()
                    conn.close()

            # --- ANR download attachments ---
            st.divider()
            st.markdown("#### 📎 Download AND Attachments")
            import zipfile as _zipfile_anr, io as _io_anr
            _sel_anr = edited_anr_df[edited_anr_df['Select'] == True] if 'Select' in edited_anr_df.columns else pd.DataFrame()
            _sel_anr_ids = [int(r) for r in _sel_anr['id'].tolist()] if not _sel_anr.empty else []
            if st.button('📥 Download Attachments for Selected Rows', key='dl_anr_sel_btn', disabled=len(_sel_anr_ids) == 0):
                _conn_az = get_connection()
                if _conn_az:
                    try:
                        _cur_az = _conn_az.cursor()
                        _cur_az.execute(
                            'SELECT aa.attachment_name, aa.attachment_data, ar.nuestra_referencia '
                            'FROM anr_invoice_attachments aa '
                            'JOIN anr_invoice_requests ar ON aa.anr_invoice_request_id = ar.id '
                            'WHERE ar.id = ANY(%s) ORDER BY ar.nuestra_referencia, aa.attachment_number',
                            (_sel_anr_ids,)
                        )
                        _rows_az = _cur_az.fetchall()
                        if _rows_az:
                            _buf_a = _io_anr.BytesIO()
                            with _zipfile_anr.ZipFile(_buf_a, 'w', _zipfile_anr.ZIP_DEFLATED) as _zf_a:
                                for _an, _ad, _ref in _rows_az:
                                    _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                    _zf_a.writestr(f'{_safe}/{_an}', bytes(_ad))
                            st.session_state['dl_anr_zip_bytes'] = _buf_a.getvalue()
                            st.session_state['dl_anr_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _sel_anr['nuestra_referencia'].tolist()))) if not _sel_anr.empty else 'anr_attachments'
                            st.rerun()
                        else:
                            st.warning('No attachments found for selected rows.')
                        _cur_az.close()
                    except Exception as _eaz:
                        st.error(f'ZIP Error: {_eaz}')
                    finally:
                        release_connection(_conn_az)
            if st.session_state.get('dl_anr_zip_bytes'):
                _anr_zip_refs = st.session_state.get('dl_anr_zip_refs', 'anr_attachments')
                def _clear_anr_zip():
                    st.session_state.pop('dl_anr_zip_bytes', None)
                    st.session_state.pop('dl_anr_zip_refs', None)
                st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_anr_zip_bytes'], file_name=f'{_anr_zip_refs}.zip', mime='application/zip', key='dl_anr_zip_btn', on_click=_clear_anr_zip)

            # --- ANR upload attachments ---
            st.divider()
            st.markdown("#### 📤 Upload Attachments to Selected Rows")
            _anr_upload_files = st.file_uploader(
                "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="anr_upload_att", accept_multiple_files=True
            )
            if st.button('📤 Upload to Selected Rows', key='ul_anr_btn', disabled=len(_sel_anr_ids) == 0 or not _anr_upload_files):
                _conn_au = get_connection()
                if _conn_au:
                    try:
                        _cur_au = _conn_au.cursor()
                        _total = 0
                        for _rid in _sel_anr_ids:
                            for _uf in _anr_upload_files:
                                _uf.seek(0)
                                _cur_au.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM anr_invoice_attachments WHERE anr_invoice_request_id = %s", (_rid,))
                                _next_num = _cur_au.fetchone()[0]
                                _cur_au.execute(
                                    "INSERT INTO anr_invoice_attachments (anr_invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                    (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                                )
                                _total += 1
                        _conn_au.commit()
                        _cur_au.close()
                        st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_anr_ids)} row(s)")
                        st.rerun()
                    except Exception as _eau:
                        st.error(f'Upload Error: {_eau}')
                    finally:
                        release_connection(_conn_au)

        if get_odoo_client() is not None:
            _anr_sync_col1, _anr_sync_col2 = st.columns([1, 3])
            with _anr_sync_col1:
                _anr_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="anr_sync_days")
            with _anr_sync_col2:
                st.write("")
                st.write("")
                if st.button("🔄 Sync with Odoo", key="odoo_sync_anr"):
                    with st.spinner("Syncing…"):
                        _upd, _chk = sync_odoo_payment_status("anr_invoice_requests", days=_anr_sync_days)
                    st.session_state.pop('df_anr_view', None)
                    if _upd:
                        st.session_state['_anr_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                    elif _chk:
                        st.session_state['_anr_sync_msg'] = ('info', "All records are up to date.")
                    else:
                        st.session_state['_anr_sync_msg'] = ('info', "No Odoo-linked records found for AND.")
                    st.rerun()
        if df_anr_view is not None and not df_anr_view.empty:
            _anr_editor_fragment()
        else:
            st.info("No AND invoice requests found.")

    elif form_type == "DF":
        ensure_df_tables()
        st.markdown("### DF Invoice History")
        _df_sync_msg = st.session_state.pop('_df_sync_msg', None)
        if _df_sync_msg:
            getattr(st, _df_sync_msg[0])(_df_sync_msg[1])
        df_search_q = st.text_input("Search DF Requests", placeholder="Search by client, reference, siniestro...", key="df_search_q")
        df_current_search = df_search_q.strip() if df_search_q else ""

        # --- Data fetching & processing ---
        if ('df_df_view' not in st.session_state or
            st.session_state.get('df_last_search') != df_current_search):
            df_df_fresh = search_df_invoice_requests(df_current_search if df_current_search else None)
            if df_df_fresh is not None and not df_df_fresh.empty:
                def df_calculate_status(row):
                    cn_num = row.get('nota_de_credito')
                    if pd.notna(cn_num) and str(cn_num).strip() != '' and str(cn_num).strip() != '0':
                        return '🔴 CN Done'
                    inv_num = row.get('factura')
                    if pd.isna(inv_num) or (pd.notna(inv_num) and float(inv_num) == 0):
                        return '⚪ Pending'
                    else:
                        return '🟢 Invoiced'
                df_df_fresh['Status'] = df_df_fresh.apply(df_calculate_status, axis=1)
                df_df_fresh['has_attachment'] = df_df_fresh['attachment_count'].apply(lambda x: '📎' if x > 0 else '')
                df_df_fresh = df_df_fresh.drop(columns=['attachment_count'], errors='ignore')
                df_df_fresh['Select'] = False
                cols_df = df_df_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols_df:
                        cols_df.remove(_c)
                df_df_fresh = df_df_fresh[['Select', 'Status', 'has_attachment'] + cols_df]
            st.session_state['df_df_view'] = df_df_fresh
            st.session_state['df_last_search'] = df_current_search

        # --- Display ---
        df_df_view = st.session_state.get('df_df_view')
        DF_NON_DB_COLUMNS = {'has_attachment', 'Select', 'Status'}

        @st.fragment
        def _df_editor_fragment():
            if user_role == "ADMIN":
                df_disabled_cols = ["id", "request_user", "created_at", "Status"]
            else:
                df_editable = {"comments"}
                df_disabled_cols = [c for c in df_df_view.columns if c not in df_editable and c not in DF_NON_DB_COLUMNS]

            edited_df_df = st.data_editor(
                df_df_view,
                column_config={
                    "id": None,
                    "created_at": st.column_config.DatetimeColumn("Created At", format="DD/MM/YYYY HH:mm"),
                    "request_user": "Email",
                    "tipo_solicitud": "Tipo Solicitud",
                    "cliente": "Cliente",
                    "tipo_caso": "Tipo de Caso",
                    "si_eligio_otro": "Si Eligió Otro",
                    "nuestra_referencia": "Nuestra Referencia",
                    "siniestro": "Siniestro",
                    "poliza": "Poliza",
                    "recupero": "Recupero",
                    "oponente": "Oponente",
                    "fecha_pago": st.column_config.DateColumn("Fecha de Pago", format="DD/MM/YYYY"),
                    "incluye_gastos_terceros": "Incluye Gastos Terceros",
                    "cliente_tpe": "Cliente (TPE)",
                    "tipo_proceso": "Tipo Proceso",
                    "nuestra_referencia_tpe": "Nuestra Referencia (TPE)",
                    "siniestro_tpe": "Siniestro (TPE)",
                    "poliza_tpe": "Poliza (TPE)",
                    "nombre_proveedor": "Nombre Proveedor",
                    "monto_adelanto": "Monto Adelanto",
                    "nombre_oponente": "Nombre Oponente",
                    "gasto_pagar_o_reintegrar": "Pagar/Reintegrar",
                    "comentarios_tpe": "Comentarios (TPE)",
                    "factura": st.column_config.NumberColumn("Factura", format="%d"),
                    "nota_de_credito": st.column_config.TextColumn("Nota de Credito"),
                    "odoo_invoice_number": st.column_config.TextColumn("Odoo Invoice #", disabled=True),
                    "comments": "Comments",
                    "has_attachment": st.column_config.TextColumn("📎", disabled=True, width="small"),
                    "Select": st.column_config.CheckboxColumn("Select", default=False),
                },
                disabled=df_disabled_cols,
                use_container_width=True,
                hide_index=True,
                key="df_history_editor"
            )

            # --- DF inline edits ---
            df_state = st.session_state.get("df_history_editor", {})
            df_edits = df_state.get("edited_rows", {})
            if df_edits and any(c not in DF_NON_DB_COLUMNS for ch in df_edits.values() for c in ch) and df_edits != st.session_state.get('_df_last_processed_edits'):
                st.session_state['_df_last_processed_edits'] = dict(df_edits)
                if 'df_df_view' in st.session_state:
                    del st.session_state['df_df_view']
                conn = get_connection()
                cur = conn.cursor()
                try:
                    for row_idx, changes in df_edits.items():
                        original_row = df_df_view.iloc[row_idx]
                        row_id = original_row["id"]

                        if 'factura' in changes:
                            old_inv = original_row.get('factura')
                            new_inv = changes['factura']
                            if (pd.isna(old_inv) or old_inv == 0) and new_inv and new_inv != 0:
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('nuestra_referencia', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_invoice_ready_notification(req_user, new_inv, our_ref, cliente)

                        if 'nota_de_credito' in changes:
                            old_cn = original_row.get('nota_de_credito')
                            new_cn = changes['nota_de_credito']
                            if (pd.isna(old_cn) or str(old_cn).strip() in ('', '0')) and new_cn and str(new_cn).strip() not in ('', '0'):
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('nuestra_referencia', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_credit_note_ready_notification(req_user, new_cn, our_ref, cliente)

                        for col, val in changes.items():
                            if col in DF_NON_DB_COLUMNS:
                                continue
                            old_val = original_row[col]
                            if col == 'factura':
                                if pd.isna(val) or val == '':
                                    val = None
                                else:
                                    try:
                                        val = int(float(val))
                                    except (ValueError, TypeError):
                                        val = None
                            elif col == 'nota_de_credito':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            log_audit("df_invoice_requests", col, row_id, old_val, val)
                            cur.execute(f"UPDATE df_invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                    conn.commit()
                    st.toast("Changes saved automatically!", icon="✅")
                    pass  # No rerun needed
                except Exception as e:
                    st.error(f"Update Error: {e}")
                finally:
                    cur.close()
                    conn.close()

            # --- DF download attachments ---
            st.divider()
            st.markdown("#### 📎 Download DF Attachments")
            import zipfile as _zipfile_df, io as _io_df
            _sel_df = edited_df_df[edited_df_df['Select'] == True] if 'Select' in edited_df_df.columns else pd.DataFrame()
            _sel_df_ids = [int(r) for r in _sel_df['id'].tolist()] if not _sel_df.empty else []
            if st.button('📥 Download Attachments for Selected Rows', key='dl_df_sel_btn', disabled=len(_sel_df_ids) == 0):
                _conn_dz = get_connection()
                if _conn_dz:
                    try:
                        _cur_dz = _conn_dz.cursor()
                        _cur_dz.execute(
                            'SELECT da.attachment_name, da.attachment_data, dr.nuestra_referencia '
                            'FROM df_invoice_attachments da '
                            'JOIN df_invoice_requests dr ON da.df_invoice_request_id = dr.id '
                            'WHERE dr.id = ANY(%s) ORDER BY dr.nuestra_referencia, da.attachment_number',
                            (_sel_df_ids,)
                        )
                        _rows_dz = _cur_dz.fetchall()
                        if _rows_dz:
                            _buf_d = _io_df.BytesIO()
                            with _zipfile_df.ZipFile(_buf_d, 'w', _zipfile_df.ZIP_DEFLATED) as _zf_d:
                                for _an, _ad, _ref in _rows_dz:
                                    _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                    _zf_d.writestr(f'{_safe}/{_an}', bytes(_ad))
                            st.session_state['dl_df_zip_bytes'] = _buf_d.getvalue()
                            st.session_state['dl_df_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _sel_df['nuestra_referencia'].tolist()))) if not _sel_df.empty else 'df_attachments'
                            st.rerun()
                        else:
                            st.warning('No attachments found for selected rows.')
                        _cur_dz.close()
                    except Exception as _edz:
                        st.error(f'ZIP Error: {_edz}')
                    finally:
                        release_connection(_conn_dz)
            if st.session_state.get('dl_df_zip_bytes'):
                _df_zip_refs = st.session_state.get('dl_df_zip_refs', 'df_attachments')
                def _clear_df_zip():
                    st.session_state.pop('dl_df_zip_bytes', None)
                    st.session_state.pop('dl_df_zip_refs', None)
                st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_df_zip_bytes'], file_name=f'{_df_zip_refs}.zip', mime='application/zip', key='dl_df_zip_btn', on_click=_clear_df_zip)

            # --- DF upload attachments ---
            st.divider()
            st.markdown("#### 📤 Upload Attachments to Selected Rows")
            _df_upload_files = st.file_uploader(
                "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="df_upload_att", accept_multiple_files=True
            )
            if st.button('📤 Upload to Selected Rows', key='ul_df_btn', disabled=len(_sel_df_ids) == 0 or not _df_upload_files):
                _conn_du = get_connection()
                if _conn_du:
                    try:
                        _cur_du = _conn_du.cursor()
                        _total = 0
                        for _rid in _sel_df_ids:
                            for _uf in _df_upload_files:
                                _uf.seek(0)
                                _cur_du.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM df_invoice_attachments WHERE df_invoice_request_id = %s", (_rid,))
                                _next_num = _cur_du.fetchone()[0]
                                _cur_du.execute(
                                    "INSERT INTO df_invoice_attachments (df_invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                    (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                                )
                                _total += 1
                        _conn_du.commit()
                        _cur_du.close()
                        st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_df_ids)} row(s)")
                        st.rerun()
                    except Exception as _edu:
                        st.error(f'Upload Error: {_edu}')
                    finally:
                        release_connection(_conn_du)

        if get_odoo_client() is not None:
            _df_sync_col1, _df_sync_col2 = st.columns([1, 3])
            with _df_sync_col1:
                _df_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="df_sync_days")
            with _df_sync_col2:
                st.write("")
                st.write("")
                if st.button("🔄 Sync with Odoo", key="odoo_sync_df"):
                    with st.spinner("Syncing…"):
                        _upd, _chk = sync_odoo_payment_status("df_invoice_requests", days=_df_sync_days)
                    st.session_state.pop('df_df_view', None)
                    if _upd:
                        st.session_state['_df_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                    elif _chk:
                        st.session_state['_df_sync_msg'] = ('info', "All records are up to date.")
                    else:
                        st.session_state['_df_sync_msg'] = ('info', "No Odoo-linked records found for DF.")
                    st.rerun()
        if df_df_view is not None and not df_df_view.empty:
            _df_editor_fragment()
        else:
            st.info("No DF invoice requests found.")

    elif form_type == "BA":
        ensure_ba_tables()
        st.markdown("### BA Invoice History")
        _ba_sync_msg = st.session_state.pop('_ba_sync_msg', None)
        if _ba_sync_msg:
            getattr(st, _ba_sync_msg[0])(_ba_sync_msg[1])
        ba_search_q = st.text_input("Search BA Requests", placeholder="Search by client, reference, servicio...", key="ba_search_q")
        ba_current_search = ba_search_q.strip() if ba_search_q else ""

        if ('df_ba_view' not in st.session_state or
            st.session_state.get('ba_last_search') != ba_current_search):
            df_ba_fresh = search_ba_invoice_requests(ba_current_search if ba_current_search else None)
            if df_ba_fresh is not None and not df_ba_fresh.empty:
                if 'factura' in df_ba_fresh.columns:
                    df_ba_fresh['factura'] = df_ba_fresh['factura'].apply(
                        lambda x: str(int(x)) if pd.notna(x) and str(x).strip() not in ('', 'nan') and str(x).replace('.','',1).isdigit() else (str(x).strip() if pd.notna(x) else '')
                    )
                def ba_calculate_status(row):
                    cn_num = row.get('nota_de_credito')
                    if pd.notna(cn_num) and str(cn_num).strip() != '' and str(cn_num).strip() != '0':
                        return '🔴 CN Done'
                    inv_num = row.get('factura')
                    if pd.isna(inv_num) or str(inv_num).strip() in ('', '0'):
                        return '⚪ Pending'
                    else:
                        return '🟢 Invoiced'
                df_ba_fresh['Status'] = df_ba_fresh.apply(ba_calculate_status, axis=1)
                df_ba_fresh['has_attachment'] = df_ba_fresh['attachment_count'].apply(lambda x: '📎' if x > 0 else '')
                df_ba_fresh = df_ba_fresh.drop(columns=['attachment_count'], errors='ignore')
                df_ba_fresh['Select'] = False
                cols_ba = df_ba_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols_ba:
                        cols_ba.remove(_c)
                df_ba_fresh = df_ba_fresh[['Select', 'Status', 'has_attachment'] + cols_ba]
            st.session_state['df_ba_view'] = df_ba_fresh
            st.session_state['ba_last_search'] = ba_current_search

        df_ba_view = st.session_state.get('df_ba_view')
        BA_NON_DB_COLUMNS = {'has_attachment', 'Select', 'Status'}

        @st.fragment
        def _ba_editor_fragment():
            if user_role == "ADMIN":
                ba_disabled_cols = ["id", "request_user", "created_at", "Status"]
            else:
                ba_editable = {"comments"}
                ba_disabled_cols = [c for c in df_ba_view.columns if c not in ba_editable and c not in BA_NON_DB_COLUMNS]

            edited_ba_df = st.data_editor(
                df_ba_view,
                column_config={
                    "id": None,
                    "created_at": st.column_config.DatetimeColumn("Created At", format="DD/MM/YYYY HH:mm"),
                    "request_user": "Email",
                    "tipo_pedido": "Tipo de Pedido",
                    "cliente_cuit": "Cliente y CUIT",
                    "referencia_barbuss": "Referencia Barbuss",
                    "referencia_cliente": "Referencia Cliente",
                    "servicio_facturar": "Servicio a Facturar",
                    "monto_recuperado_ars": "Monto Recuperado ARS",
                    "monto_facturar": "Monto a Facturar",
                    "monto_gastos": "Monto Gastos",
                    "caso_factura_anular": "Caso/Factura a Anular",
                    "factura": st.column_config.TextColumn("Factura"),
                    "nota_de_credito": st.column_config.TextColumn("Nota de Credito"),
                    "odoo_invoice_number": None,
                    "comments": "Comments",
                    "has_attachment": st.column_config.TextColumn("📎", disabled=True, width="small"),
                    "Select": st.column_config.CheckboxColumn("Select", default=False),
                },
                disabled=ba_disabled_cols,
                use_container_width=True,
                hide_index=True,
                key="ba_history_editor"
            )

            ba_state = st.session_state.get("ba_history_editor", {})
            ba_edits = ba_state.get("edited_rows", {})
            if ba_edits and any(c not in BA_NON_DB_COLUMNS for ch in ba_edits.values() for c in ch) and ba_edits != st.session_state.get('_ba_last_processed_edits'):
                st.session_state['_ba_last_processed_edits'] = dict(ba_edits)
                if 'df_ba_view' in st.session_state:
                    del st.session_state['df_ba_view']
                conn = get_connection()
                cur = conn.cursor()
                try:
                    for row_idx, changes in ba_edits.items():
                        original_row = df_ba_view.iloc[row_idx]
                        row_id = original_row["id"]

                        if 'factura' in changes:
                            old_inv = original_row.get('factura')
                            new_inv = changes['factura']
                            old_empty = pd.isna(old_inv) or str(old_inv).strip() in ('', '0')
                            new_set = new_inv and str(new_inv).strip() not in ('', '0')
                            if old_empty and new_set:
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('referencia_barbuss', '')
                                cliente = original_row.get('cliente_cuit', '')
                                if req_user:
                                    send_invoice_ready_notification(req_user, new_inv, our_ref, cliente)

                        if 'nota_de_credito' in changes:
                            old_cn = original_row.get('nota_de_credito')
                            new_cn = changes['nota_de_credito']
                            if (pd.isna(old_cn) or str(old_cn).strip() in ('', '0')) and new_cn and str(new_cn).strip() not in ('', '0'):
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('referencia_barbuss', '')
                                cliente = original_row.get('cliente_cuit', '')
                                if req_user:
                                    send_credit_note_ready_notification(req_user, new_cn, our_ref, cliente)

                        for col, val in changes.items():
                            if col in BA_NON_DB_COLUMNS:
                                continue
                            old_val = original_row[col]
                            if col == 'factura':
                                if pd.isna(val) or val == '':
                                    val = None
                                else:
                                    try:
                                        val = int(float(val))
                                    except (ValueError, TypeError):
                                        val = None
                            elif col == 'nota_de_credito':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            log_audit("ba_invoice_requests", col, row_id, old_val, val)
                            cur.execute(f"UPDATE ba_invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                    conn.commit()
                    st.toast("Changes saved automatically!", icon="✅")
                    pass  # No rerun needed
                except Exception as e:
                    st.error(f"Update Error: {e}")
                finally:
                    cur.close()
                    conn.close()

            # --- BA download attachments ---
            st.divider()
            st.markdown("#### 📎 Download BA Attachments")
            import zipfile as _zipfile_ba, io as _io_ba
            _sel_ba = edited_ba_df[edited_ba_df['Select'] == True] if 'Select' in edited_ba_df.columns else pd.DataFrame()
            _sel_ba_ids = [int(r) for r in _sel_ba['id'].tolist()] if not _sel_ba.empty else []
            if st.button('📥 Download Attachments for Selected Rows', key='dl_ba_sel_btn', disabled=len(_sel_ba_ids) == 0):
                _conn_bz = get_connection()
                if _conn_bz:
                    try:
                        _cur_bz = _conn_bz.cursor()
                        _cur_bz.execute(
                            'SELECT ba.attachment_name, ba.attachment_data, br.referencia_barbuss '
                            'FROM ba_invoice_attachments ba '
                            'JOIN ba_invoice_requests br ON ba.ba_invoice_request_id = br.id '
                            'WHERE br.id = ANY(%s) ORDER BY br.referencia_barbuss, ba.attachment_number',
                            (_sel_ba_ids,)
                        )
                        _rows_bz = _cur_bz.fetchall()
                        if _rows_bz:
                            _buf_b = _io_ba.BytesIO()
                            with _zipfile_ba.ZipFile(_buf_b, 'w', _zipfile_ba.ZIP_DEFLATED) as _zf_b:
                                for _an, _ad, _ref in _rows_bz:
                                    _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                    _zf_b.writestr(f'{_safe}/{_an}', bytes(_ad))
                            st.session_state['dl_ba_zip_bytes'] = _buf_b.getvalue()
                            st.session_state['dl_ba_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _sel_ba['referencia_barbuss'].tolist()))) if not _sel_ba.empty else 'ba_attachments'
                            st.rerun()
                        else:
                            st.warning('No attachments found for selected rows.')
                        _cur_bz.close()
                    except Exception as _ebz:
                        st.error(f'ZIP Error: {_ebz}')
                    finally:
                        release_connection(_conn_bz)
            if st.session_state.get('dl_ba_zip_bytes'):
                _ba_zip_refs = st.session_state.get('dl_ba_zip_refs', 'ba_attachments')
                def _clear_ba_zip():
                    st.session_state.pop('dl_ba_zip_bytes', None)
                    st.session_state.pop('dl_ba_zip_refs', None)
                st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_ba_zip_bytes'], file_name=f'{_ba_zip_refs}.zip', mime='application/zip', key='dl_ba_zip_btn', on_click=_clear_ba_zip)

            # --- BA upload attachments ---
            st.divider()
            st.markdown("#### 📤 Upload Attachments to Selected Rows")
            _ba_upload_files = st.file_uploader(
                "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="ba_upload_att", accept_multiple_files=True
            )
            if st.button('📤 Upload to Selected Rows', key='ul_ba_btn', disabled=len(_sel_ba_ids) == 0 or not _ba_upload_files):
                _conn_bu = get_connection()
                if _conn_bu:
                    try:
                        _cur_bu = _conn_bu.cursor()
                        _total = 0
                        for _rid in _sel_ba_ids:
                            for _uf in _ba_upload_files:
                                _uf.seek(0)
                                _cur_bu.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM ba_invoice_attachments WHERE ba_invoice_request_id = %s", (_rid,))
                                _next_num = _cur_bu.fetchone()[0]
                                _cur_bu.execute(
                                    "INSERT INTO ba_invoice_attachments (ba_invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                    (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                                )
                                _total += 1
                        _conn_bu.commit()
                        _cur_bu.close()
                        st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_ba_ids)} row(s)")
                        st.rerun()
                    except Exception as _ebu:
                        st.error(f'Upload Error: {_ebu}')
                    finally:
                        release_connection(_conn_bu)

        if get_odoo_client() is not None:
            _ba_sync_col1, _ba_sync_col2 = st.columns([1, 3])
            with _ba_sync_col1:
                _ba_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="ba_sync_days")
            with _ba_sync_col2:
                st.write("")
                st.write("")
                if st.button("🔄 Sync with Odoo", key="odoo_sync_ba"):
                    with st.spinner("Syncing…"):
                        _upd, _chk = sync_odoo_payment_status(
                            "ba_invoice_requests",
                            invoice_number_col="factura",
                            days=_ba_sync_days,
                            credit_note_col="nota_de_credito",
                            service_billed_col="tipo_pedido",
                        )
                        # Propagate credit note number to the original invoice row
                        _ba_prop_conn = get_connection()
                        if _ba_prop_conn:
                            try:
                                _ba_prop_cur = _ba_prop_conn.cursor()
                                _ba_prop_cur.execute("""
                                    UPDATE ba_invoice_requests AS orig
                                    SET nota_de_credito = cn.nota_de_credito
                                    FROM ba_invoice_requests AS cn
                                    WHERE cn.tipo_pedido ILIKE '%nota%cr%'
                                      AND cn.nota_de_credito IS NOT NULL
                                      AND cn.caso_factura_anular IS NOT NULL
                                      AND orig.factura::TEXT = cn.caso_factura_anular::TEXT
                                      AND orig.id != cn.id
                                      AND orig.nota_de_credito IS DISTINCT FROM cn.nota_de_credito
                                """)
                                _ba_prop_conn.commit()
                                _ba_prop_cur.close()
                            finally:
                                release_connection(_ba_prop_conn)
                    st.session_state.pop('df_ba_view', None)
                    if _upd:
                        st.session_state['_ba_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                    elif _chk:
                        st.session_state['_ba_sync_msg'] = ('info', "All records are up to date.")
                    else:
                        st.session_state['_ba_sync_msg'] = ('info', "No Odoo-linked records found for BA.")
                    st.rerun()
        if df_ba_view is not None and not df_ba_view.empty:
            _ba_editor_fragment()
        else:
            st.info("No BA invoice requests found.")

    elif form_type == "LIQUIDADORES":
        ensure_liquidadores_tables()
        st.markdown("### LIQUIDADORES Invoice History")
        _liq_sync_msg = st.session_state.pop('_liq_sync_msg', None)
        if _liq_sync_msg:
            getattr(st, _liq_sync_msg[0])(_liq_sync_msg[1])
        liq_search_q = st.text_input("Search LIQUIDADORES Requests", placeholder="Search by client, siniestro, SCL ref, póliza...", key="liq_search_q")
        liq_current_search = liq_search_q.strip() if liq_search_q else ""

        if ('df_liq_view' not in st.session_state or
            st.session_state.get('liq_last_search') != liq_current_search):
            df_liq_fresh = search_liquidadores_invoice_requests(liq_current_search if liq_current_search else None)
            if df_liq_fresh is not None and not df_liq_fresh.empty:
                def liq_calculate_status(row):
                    cn_num = row.get('nota_de_credito')
                    if pd.notna(cn_num) and str(cn_num).strip() != '' and str(cn_num).strip() != '0':
                        return '🔴 CN Done'
                    inv_num = row.get('factura')
                    if pd.isna(inv_num) or (pd.notna(inv_num) and float(inv_num) == 0):
                        return '⚪ Pending'
                    else:
                        return '🟢 Invoiced'
                df_liq_fresh['Status'] = df_liq_fresh.apply(liq_calculate_status, axis=1)
                df_liq_fresh['has_attachment'] = df_liq_fresh['attachment_count'].apply(lambda x: '📎' if x > 0 else '')
                df_liq_fresh = df_liq_fresh.drop(columns=['attachment_count'], errors='ignore')
                df_liq_fresh['Select'] = False
                cols_liq = df_liq_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols_liq:
                        cols_liq.remove(_c)
                df_liq_fresh = df_liq_fresh[['Select', 'Status', 'has_attachment'] + cols_liq]
            st.session_state['df_liq_view'] = df_liq_fresh
            st.session_state['liq_last_search'] = liq_current_search

        df_liq_view = st.session_state.get('df_liq_view')
        LIQ_NON_DB_COLUMNS = {'has_attachment', 'Select', 'Status'}

        @st.fragment
        def _liq_editor_fragment():
            if user_role == "ADMIN":
                liq_disabled_cols = ["id", "request_user", "created_at", "Status"]
            else:
                liq_editable = {"comments"}
                liq_disabled_cols = [c for c in df_liq_view.columns if c not in liq_editable and c not in LIQ_NON_DB_COLUMNS]

            edited_liq_df = st.data_editor(
                df_liq_view,
                column_config={
                    "id": None,
                    "created_at": st.column_config.DatetimeColumn("Created At", format="DD/MM/YYYY HH:mm"),
                    "request_user": "Submitted By",
                    "email": "Email",
                    "fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY"),
                    "tipo_documento": "Tipo Documento",
                    "factura_que_anula": "Factura que Anula",
                    "nombre_solicitante": "Solicitante",
                    "cliente": "Cliente",
                    "scl_ref": "SCL Ref",
                    "numero_siniestro": "N° Siniestro",
                    "numero_poliza": "N° Póliza",
                    "contacto_cia_seguros": "Contacto Cía. Seguros",
                    "monto_honorarios_uf": st.column_config.NumberColumn("Monto Hon. UF", format="%.4f"),
                    "valor_uf": st.column_config.NumberColumn("Valor UF", format="%.4f"),
                    "monto_clp": st.column_config.NumberColumn("Monto CLP", format="%.2f"),
                    "factura": st.column_config.NumberColumn("Factura", format="%d"),
                    "nota_de_credito": st.column_config.TextColumn("Nota de Credito"),
                    "odoo_invoice_number": st.column_config.TextColumn("Odoo Invoice #", disabled=True),
                    "comments": "Comments",
                    "has_attachment": st.column_config.TextColumn("📎", disabled=True, width="small"),
                    "Select": st.column_config.CheckboxColumn("Select", default=False),
                },
                disabled=liq_disabled_cols,
                use_container_width=True,
                hide_index=True,
                key="liq_history_editor"
            )

            # --- LIQUIDADORES inline edits ---
            liq_state = st.session_state.get("liq_history_editor", {})
            liq_edits = liq_state.get("edited_rows", {})
            if liq_edits and any(c not in LIQ_NON_DB_COLUMNS for ch in liq_edits.values() for c in ch) and liq_edits != st.session_state.get('_liq_last_processed_edits'):
                st.session_state['_liq_last_processed_edits'] = dict(liq_edits)
                if 'df_liq_view' in st.session_state:
                    del st.session_state['df_liq_view']
                conn = get_connection()
                cur = conn.cursor()
                try:
                    for row_idx, changes in liq_edits.items():
                        original_row = df_liq_view.iloc[row_idx]
                        row_id = original_row["id"]

                        if 'factura' in changes:
                            old_inv = original_row.get('factura')
                            new_inv = changes['factura']
                            if (pd.isna(old_inv) or old_inv == 0) and new_inv and new_inv != 0:
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('scl_ref', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_invoice_ready_notification(req_user, new_inv, our_ref, cliente)

                        if 'nota_de_credito' in changes:
                            old_cn = original_row.get('nota_de_credito')
                            new_cn = changes['nota_de_credito']
                            if (pd.isna(old_cn) or str(old_cn).strip() in ('', '0')) and new_cn and str(new_cn).strip() not in ('', '0'):
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('scl_ref', '')
                                cliente = original_row.get('cliente', '')
                                if req_user:
                                    send_credit_note_ready_notification(req_user, new_cn, our_ref, cliente)
                        for col, val in changes.items():
                            if col in LIQ_NON_DB_COLUMNS:
                                continue
                            old_val = original_row[col]
                            if col == 'factura':
                                if pd.isna(val) or val == '':
                                    val = None
                                else:
                                    try:
                                        val = int(float(val))
                                    except (ValueError, TypeError):
                                        val = None
                            elif col == 'nota_de_credito':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            log_audit("liq_invoice_requests", col, row_id, old_val, val)
                            cur.execute(f"UPDATE liq_invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                    conn.commit()
                    st.toast("Changes saved automatically!", icon="✅")
                    pass  # No rerun needed
                except Exception as e:
                    st.error(f"Update Error: {e}")
                finally:
                    cur.close()
                    conn.close()

            # --- LIQUIDADORES download attachments ---
            st.divider()
            st.markdown("#### 📎 Download LIQUIDADORES Attachments")
            import zipfile as _zipfile_liq, io as _io_liq
            _sel_liq = edited_liq_df[edited_liq_df['Select'] == True] if 'Select' in edited_liq_df.columns else pd.DataFrame()
            _sel_liq_ids = [int(r) for r in _sel_liq['id'].tolist()] if not _sel_liq.empty else []
            if st.button('📥 Download Attachments for Selected Rows', key='dl_liq_sel_btn', disabled=len(_sel_liq_ids) == 0):
                _conn_lz = get_connection()
                if _conn_lz:
                    try:
                        _cur_lz = _conn_lz.cursor()
                        _cur_lz.execute(
                            'SELECT la.attachment_name, la.attachment_data, lr.scl_ref '
                            'FROM liq_invoice_attachments la '
                            'JOIN liq_invoice_requests lr ON la.liq_invoice_request_id = lr.id '
                            'WHERE lr.id = ANY(%s) ORDER BY lr.scl_ref, la.attachment_number',
                            (_sel_liq_ids,)
                        )
                        _rows_lz = _cur_lz.fetchall()
                        if _rows_lz:
                            _buf_l = _io_liq.BytesIO()
                            with _zipfile_liq.ZipFile(_buf_l, 'w', _zipfile_liq.ZIP_DEFLATED) as _zf_l:
                                for _an, _ad, _ref in _rows_lz:
                                    _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                    _zf_l.writestr(f'{_safe}/{_an}', bytes(_ad))
                            st.session_state['dl_liq_zip_bytes'] = _buf_l.getvalue()
                            st.session_state['dl_liq_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _sel_liq['scl_ref'].tolist()))) if not _sel_liq.empty else 'liq_attachments'
                        else:
                            st.warning('No attachments found for selected rows.')
                        _cur_lz.close()
                    except Exception as _elz:
                        st.error(f'ZIP Error: {_elz}')
                    finally:
                        release_connection(_conn_lz)
            if st.session_state.get('dl_liq_zip_bytes'):
                _liq_zip_refs = st.session_state.get('dl_liq_zip_refs', 'liq_attachments')
                def _clear_liq_zip():
                    st.session_state.pop('dl_liq_zip_bytes', None)
                    st.session_state.pop('dl_liq_zip_refs', None)
                st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_liq_zip_bytes'], file_name=f'{_liq_zip_refs}.zip', mime='application/zip', key='dl_liq_zip_btn', on_click=_clear_liq_zip)

            # --- LIQUIDADORES upload attachments ---
            st.divider()
            st.markdown("#### 📤 Upload Attachments to Selected Rows")
            _liq_upload_files = st.file_uploader(
                "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="liq_upload_att", accept_multiple_files=True
            )
            if st.button('📤 Upload to Selected Rows', key='ul_liq_btn', disabled=len(_sel_liq_ids) == 0 or not _liq_upload_files):
                _conn_lu = get_connection()
                if _conn_lu:
                    try:
                        _cur_lu = _conn_lu.cursor()
                        _total = 0
                        for _rid in _sel_liq_ids:
                            for _uf in _liq_upload_files:
                                _uf.seek(0)
                                _cur_lu.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM liq_invoice_attachments WHERE liq_invoice_request_id = %s", (_rid,))
                                _next_num = _cur_lu.fetchone()[0]
                                _cur_lu.execute(
                                    "INSERT INTO liq_invoice_attachments (liq_invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                    (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                                )
                                _total += 1
                        _conn_lu.commit()
                        _cur_lu.close()
                        st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_liq_ids)} row(s)")
                        st.rerun()
                    except Exception as _elu:
                        st.error(f'Upload Error: {_elu}')
                    finally:
                        release_connection(_conn_lu)

        if get_odoo_client() is not None:
            _liq_sync_col1, _liq_sync_col2 = st.columns([1, 3])
            with _liq_sync_col1:
                _liq_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="liq_sync_days")
            with _liq_sync_col2:
                st.write("")
                st.write("")
                if st.button("🔄 Sync with Odoo", key="odoo_sync_liq"):
                    with st.spinner("Syncing…"):
                        _upd, _chk = sync_odoo_payment_status(
                            "liq_invoice_requests",
                            days=_liq_sync_days,
                            credit_note_col="nota_de_credito",
                            service_billed_col="tipo_documento",
                        )
                        # Propagate credit note number to the original invoice row
                        _liq_prop_conn = get_connection()
                        if _liq_prop_conn:
                            try:
                                _liq_prop_cur = _liq_prop_conn.cursor()
                                _liq_prop_cur.execute("""
                                    UPDATE liq_invoice_requests AS orig
                                    SET nota_de_credito = cn.nota_de_credito
                                    FROM liq_invoice_requests AS cn
                                    WHERE cn.tipo_documento ILIKE '%nota%cr%'
                                      AND cn.nota_de_credito IS NOT NULL
                                      AND cn.factura_que_anula IS NOT NULL
                                      AND orig.odoo_invoice_number = cn.factura_que_anula
                                      AND orig.id != cn.id
                                      AND orig.nota_de_credito IS DISTINCT FROM cn.nota_de_credito
                                """)
                                _liq_prop_conn.commit()
                                _liq_prop_cur.close()
                            finally:
                                release_connection(_liq_prop_conn)
                    st.session_state.pop('df_liq_view', None)
                    if _upd:
                        st.session_state['_liq_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                    elif _chk:
                        st.session_state['_liq_sync_msg'] = ('info', "All records are up to date.")
                    else:
                        st.session_state['_liq_sync_msg'] = ('info', "No Odoo-linked records found for LIQUIDADORES.")
                    st.rerun()
        if df_liq_view is not None and not df_liq_view.empty:
            _liq_editor_fragment()
        else:
            st.info("No LIQUIDADORES invoice requests found.")

    elif False:  # Suite history disabled for prod — restore: change to `elif form_type == "Suite":`
        ensure_suite_tables()
        st.markdown("### Suite Invoice History")
        _suite_sync_msg = st.session_state.pop('_suite_sync_msg', None)
        if _suite_sync_msg:
            getattr(st, _suite_sync_msg[0])(_suite_sync_msg[1])
        suite_search_q = st.text_input("Search Suite Requests", placeholder="Search by client, reference, assured, payer...", key="suite_search_q")
        suite_current_search = suite_search_q.strip() if suite_search_q else ""

        if ('df_suite_view' not in st.session_state or
            st.session_state.get('suite_last_search') != suite_current_search):
            df_suite_fresh = search_suite_invoice_requests(suite_current_search if suite_current_search else None)
            if df_suite_fresh is not None and not df_suite_fresh.empty:
                def suite_calculate_status(row):
                    cn_num = row.get('nota_de_credito')
                    if pd.notna(cn_num) and str(cn_num).strip() not in ('', '0'):
                        return '🔴 CN Done'
                    inv_num = row.get('factura')
                    if pd.isna(inv_num) or (pd.notna(inv_num) and float(inv_num) == 0):
                        return '⚪ Pending'
                    return '🟢 Invoiced'
                df_suite_fresh['Status'] = df_suite_fresh.apply(suite_calculate_status, axis=1)
                df_suite_fresh['has_attachment'] = df_suite_fresh['attachment_count'].apply(lambda x: '📎' if x > 0 else '')
                df_suite_fresh = df_suite_fresh.drop(columns=['attachment_count'], errors='ignore')
                df_suite_fresh['Select'] = False
                cols_suite = df_suite_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols_suite:
                        cols_suite.remove(_c)
                df_suite_fresh = df_suite_fresh[['Select', 'Status', 'has_attachment'] + cols_suite]
            st.session_state['df_suite_view'] = df_suite_fresh
            st.session_state['suite_last_search'] = suite_current_search

        df_suite_view = st.session_state.get('df_suite_view')
        SUITE_NON_DB_COLUMNS = {'has_attachment', 'Select', 'Status'}

        @st.fragment
        def _suite_editor_fragment():
            if user_role == "ADMIN":
                suite_disabled_cols = ["id", "request_user", "created_at", "Status"]
            else:
                suite_editable = {"comments"}
                suite_disabled_cols = [c for c in df_suite_view.columns if c not in suite_editable and c not in SUITE_NON_DB_COLUMNS]

            edited_suite_df = st.data_editor(
                df_suite_view,
                column_config={
                    "id": None,
                    "created_at": st.column_config.DatetimeColumn("Created At", format="DD/MM/YYYY HH:mm"),
                    "request_user": "Email",
                    "request_date": st.column_config.DateColumn("Request Date", format="DD/MM/YYYY"),
                    "our_ref": "Our Ref",
                    "your_ref": "Your Ref",
                    "client": "Client",
                    "send_invoice_to": "Send Invoice To",
                    "recovery_group": "Recovery Group",
                    "service_type": "Service Type",
                    "currency": "Currency",
                    "recovered_amount": st.column_config.NumberColumn("Recovered Amount", format="%.2f"),
                    "received_amount": st.column_config.NumberColumn("Received Amount", format="%.2f"),
                    "received_on": st.column_config.DateColumn("Received On", format="DD/MM/YYYY"),
                    "credited_in": "Credited In",
                    "barbuss_fees": st.column_config.NumberColumn("Barbuss Fees", format="%.2f"),
                    "assured": "Assured",
                    "payer": "Payer",
                    "transfer_to": "Transfer To",
                    "specify_conditions": "Specify Conditions",
                    "comments": "Comments",
                    "factura": st.column_config.NumberColumn("Factura", format="%d"),
                    "nota_de_credito": st.column_config.TextColumn("Nota de Credito"),
                    "odoo_invoice_number": st.column_config.TextColumn("Odoo Invoice #", disabled=True),
                    "has_attachment": st.column_config.TextColumn("📎", disabled=True, width="small"),
                    "Select": st.column_config.CheckboxColumn("Select", default=False),
                },
                disabled=suite_disabled_cols,
                use_container_width=True,
                hide_index=True,
                key="suite_history_editor"
            )

            suite_state = st.session_state.get("suite_history_editor", {})
            suite_edits = suite_state.get("edited_rows", {})
            if suite_edits and any(c not in SUITE_NON_DB_COLUMNS for ch in suite_edits.values() for c in ch) and suite_edits != st.session_state.get('_suite_last_processed_edits'):
                st.session_state['_suite_last_processed_edits'] = dict(suite_edits)
                if 'df_suite_view' in st.session_state:
                    del st.session_state['df_suite_view']
                conn = get_connection()
                cur = conn.cursor()
                try:
                    for row_idx, changes in suite_edits.items():
                        original_row = df_suite_view.iloc[row_idx]
                        row_id = original_row["id"]

                        if 'factura' in changes:
                            old_inv = original_row.get('factura')
                            new_inv = changes['factura']
                            if (pd.isna(old_inv) or old_inv == 0) and new_inv and new_inv != 0:
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('our_ref', '')
                                client = original_row.get('client', '')
                                if req_user:
                                    send_invoice_ready_notification(req_user, new_inv, our_ref, client)

                        if 'nota_de_credito' in changes:
                            old_cn = original_row.get('nota_de_credito')
                            new_cn = changes['nota_de_credito']
                            if (pd.isna(old_cn) or str(old_cn).strip() in ('', '0')) and new_cn and str(new_cn).strip() not in ('', '0'):
                                req_user = original_row.get('request_user')
                                our_ref = original_row.get('our_ref', '')
                                client = original_row.get('client', '')
                                if req_user:
                                    send_credit_note_ready_notification(req_user, new_cn, our_ref, client)

                        for col, val in changes.items():
                            if col in SUITE_NON_DB_COLUMNS:
                                continue
                            old_val = original_row[col]
                            if col == 'factura':
                                if pd.isna(val) or val == '':
                                    val = None
                                else:
                                    try:
                                        val = int(float(val))
                                    except (ValueError, TypeError):
                                        val = None
                            elif col == 'nota_de_credito':
                                if pd.isna(val) or str(val).strip() == '':
                                    val = None
                                else:
                                    val = str(val).strip()
                            log_audit("suite_invoice_requests", col, row_id, old_val, val)
                            cur.execute(f"UPDATE suite_invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                    conn.commit()
                    st.toast("Changes saved automatically!", icon="✅")
                except Exception as e:
                    st.error(f"Update Error: {e}")
                finally:
                    cur.close()
                    conn.close()

            st.divider()
            st.markdown("#### 📎 Download Suite Attachments")
            import zipfile as _zipfile_suite, io as _io_suite
            _sel_suite = edited_suite_df[edited_suite_df['Select'] == True] if 'Select' in edited_suite_df.columns else pd.DataFrame()
            _sel_suite_ids = [int(r) for r in _sel_suite['id'].tolist()] if not _sel_suite.empty else []
            if st.button('📥 Download Attachments for Selected Rows', key='dl_suite_sel_btn', disabled=len(_sel_suite_ids) == 0):
                _conn_sz = get_connection()
                if _conn_sz:
                    try:
                        _cur_sz = _conn_sz.cursor()
                        _cur_sz.execute(
                            'SELECT sa.attachment_name, sa.attachment_data, sr.our_ref '
                            'FROM suite_invoice_attachments sa '
                            'JOIN suite_invoice_requests sr ON sa.suite_invoice_request_id = sr.id '
                            'WHERE sr.id = ANY(%s) ORDER BY sr.our_ref, sa.attachment_number',
                            (_sel_suite_ids,)
                        )
                        _rows_sz = _cur_sz.fetchall()
                        if _rows_sz:
                            _buf_s = _io_suite.BytesIO()
                            with _zipfile_suite.ZipFile(_buf_s, 'w', _zipfile_suite.ZIP_DEFLATED) as _zf_s:
                                for _an, _ad, _ref in _rows_sz:
                                    _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                    _zf_s.writestr(f'{_safe}/{_an}', bytes(_ad))
                            st.session_state['dl_suite_zip_bytes'] = _buf_s.getvalue()
                            st.session_state['dl_suite_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _sel_suite['our_ref'].tolist()))) if not _sel_suite.empty else 'suite_attachments'
                            st.rerun()
                        else:
                            st.warning('No attachments found for selected rows.')
                        _cur_sz.close()
                    except Exception as _esz:
                        st.error(f'ZIP Error: {_esz}')
                    finally:
                        release_connection(_conn_sz)
            if st.session_state.get('dl_suite_zip_bytes'):
                _suite_zip_refs = st.session_state.get('dl_suite_zip_refs', 'suite_attachments')
                def _clear_suite_zip():
                    st.session_state.pop('dl_suite_zip_bytes', None)
                    st.session_state.pop('dl_suite_zip_refs', None)
                st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_suite_zip_bytes'], file_name=f'{_suite_zip_refs}.zip', mime='application/zip', key='dl_suite_zip_btn', on_click=_clear_suite_zip)

            st.divider()
            st.markdown("#### 📤 Upload Attachments to Selected Rows")
            _suite_upload_files = st.file_uploader(
                "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
                key="suite_upload_att", accept_multiple_files=True
            )
            if st.button('📤 Upload to Selected Rows', key='ul_suite_btn', disabled=len(_sel_suite_ids) == 0 or not _suite_upload_files):
                _conn_su = get_connection()
                if _conn_su:
                    try:
                        _cur_su = _conn_su.cursor()
                        _total = 0
                        for _rid in _sel_suite_ids:
                            for _uf in _suite_upload_files:
                                _uf.seek(0)
                                _cur_su.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM suite_invoice_attachments WHERE suite_invoice_request_id = %s", (_rid,))
                                _next_num = _cur_su.fetchone()[0]
                                _cur_su.execute(
                                    "INSERT INTO suite_invoice_attachments (suite_invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                    (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                                )
                                _total += 1
                        _conn_su.commit()
                        _cur_su.close()
                        st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_suite_ids)} row(s)")
                        st.rerun()
                    except Exception as _esu:
                        st.error(f'Upload Error: {_esu}')
                    finally:
                        release_connection(_conn_su)

        if get_odoo_client() is not None:
            _suite_sync_col1, _suite_sync_col2 = st.columns([1, 3])
            with _suite_sync_col1:
                _suite_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="suite_sync_days")
            with _suite_sync_col2:
                st.write("")
                st.write("")
                if st.button("🔄 Sync with Odoo", key="odoo_sync_suite"):
                    with st.spinner("Syncing…"):
                        _upd, _chk = sync_odoo_payment_status(
                            "suite_invoice_requests",
                            days=_suite_sync_days,
                            credit_note_col="nota_de_credito",
                            service_billed_col="service_type",
                        )
                    st.session_state.pop('df_suite_view', None)
                    if _upd:
                        st.session_state['_suite_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                    elif _chk:
                        st.session_state['_suite_sync_msg'] = ('info', "All records are up to date.")
                    else:
                        st.session_state['_suite_sync_msg'] = ('info', "No Odoo-linked records found for Suite.")
                    st.rerun()
        if df_suite_view is not None and not df_suite_view.empty:
            _suite_editor_fragment()
        else:
            st.info("No Suite invoice requests found.")

    df_view = None
    if form_type == "Global - UK - South Africa":
        st.markdown("### Invoice Management History")
        _global_sync_msg = st.session_state.pop('_global_sync_msg', None)
        if _global_sync_msg:
            getattr(st, _global_sync_msg[0])(_global_sync_msg[1])
        filter_col0, filter_col1, filter_col2, filter_col3 = st.columns([1.5, 2.5, 1, 1])
        with filter_col0:
            search_by_label = st.selectbox("Search by", list(INVOICE_SEARCH_FIELDS.keys()), key="inv_search_by")
        with filter_col1:
            search_query = st.text_input("Search Invoices", placeholder="Search...")
        with filter_col2:
            date_from = st.date_input("From Date", value=None, key="inv_date_from")
        with filter_col3:
            date_to = st.date_input("To Date", value=None, key="inv_date_to")

        selected_field = INVOICE_SEARCH_FIELDS[search_by_label]

        # Only re-fetch data when search/field/dates change, not on every rerun
        current_search = search_query.strip() if search_query else ""
        current_field = search_by_label
        current_date_from = str(date_from) if date_from else ""
        current_date_to = str(date_to) if date_to else ""

        if ('df_view_invoice' not in st.session_state or
            st.session_state.get('invoice_last_search') != current_search or
            st.session_state.get('invoice_last_search_field') != current_field or
            st.session_state.get('invoice_last_date_from') != current_date_from or
            st.session_state.get('invoice_last_date_to') != current_date_to):

            df_view_fresh = search_invoice_requests(current_search if current_search else None, selected_field)
            
            if df_view_fresh is not None and not df_view_fresh.empty:
                # Add Status column
                def calculate_status(row):
                    cn_num = row.get('credit_note_number')
                    if pd.notna(cn_num) and str(cn_num).strip() != '' and str(cn_num).strip() != '0':
                        return '🔴 CN Done'
                    inv_num = row.get('invoice_number')
                    if pd.isna(inv_num) or str(inv_num).strip() in ('', '0'):
                        return '⚪ Pending'
                    else:
                        return '🟢 Invoiced'
                
                df_view_fresh['Status'] = df_view_fresh.apply(calculate_status, axis=1)
                if 'attachment_list' in df_view_fresh.columns:
                    df_view_fresh['has_attachment'] = df_view_fresh['attachment_list'].apply(lambda x: '📎' if pd.notna(x) and str(x).strip() != '' else '')
                else:
                    df_view_fresh['has_attachment'] = ''
                df_view_fresh['Select'] = False
                drop_cols = [c for c in ['attachment_data', 'attachment_name', 'attachment_number', 'attachment_count'] if c in df_view_fresh.columns]
                if drop_cols:
                    df_view_fresh = df_view_fresh.drop(columns=drop_cols)
                cols = df_view_fresh.columns.tolist()
                for _c in ['Select', 'Status', 'has_attachment']:
                    if _c in cols:
                        cols.remove(_c)
                df_view_fresh = df_view_fresh[['Select', 'Status', 'has_attachment'] + cols]
            
            # Apply date filters
            if df_view_fresh is not None and not df_view_fresh.empty:
                if date_from:
                    df_view_fresh = df_view_fresh[df_view_fresh['request_date'] >= date_from]
                if date_to:
                    df_view_fresh = df_view_fresh[df_view_fresh['request_date'] <= date_to]
            
            st.session_state['df_view_invoice'] = df_view_fresh
            st.session_state['invoice_last_search'] = current_search
            st.session_state['invoice_last_search_field'] = current_field
            st.session_state['invoice_last_date_from'] = current_date_from
            st.session_state['invoice_last_date_to'] = current_date_to
        
        df_view = st.session_state.get('df_view_invoice')
    
    @st.fragment
    def _invoice_editor_fragment():
        if user_role == "ADMIN":
            disabled_columns = ["id", "request_user", "Status"]
        else:
            editable_cols = {"comments", "general_comments", "additional_comments"}
            disabled_columns = [c for c in df_view.columns if c not in editable_cols]
        
        NON_DB_COLUMNS = {'Status', 'attachment_count', 'attachment_list', 'has_attachment', 'Select'}

        edited_df = st.data_editor(
            df_view,
            column_config={
                "id": None,
                "request_date": st.column_config.DateColumn("Date Requested", format="DD/MM/YYYY"),
                "created_at": st.column_config.DateColumn("Created At", format="DD/MM/YYYY HH:mm"),
                "request_user": "Created By",
                "user_name": "User Name",
                "requested": "Requested",
                "invoice_to_name": "Invoice To",
                "send_invoice_to": "Send Invoice To",
                "our_ref": "Our Reference",
                "your_ref": "Client Reference",
                "recovery_group": "Recovery Group",
                "service_billed": "Service Billed",
                "service_type": "Service Type",
                "type_of_service": "Type of Service",
                "transaction_type": None,
                "trans_type": None,
                "assured_name": "Assured",
                "assured": "Assured (Alt)",
                "type_claim": "Type of Claim",
                "currency": "Currency",
                "recovered_amount": st.column_config.NumberColumn("Recovered Amount", format="%.2f"),
                "received_amount": st.column_config.NumberColumn("Received Amount", format="%.2f"),
                "invoiced_amount": st.column_config.NumberColumn("Invoiced Amount", format="%.2f"),
                "invoice_number": st.column_config.TextColumn("Invoice Number"),
                "barbuss_fees": st.column_config.NumberColumn("Barbuss Fees", format="%.2f"),
                "surveyor_fees": st.column_config.NumberColumn("Surveyor Fees", format="%.2f"),
                "adjustment_fees": st.column_config.NumberColumn("Adjustment Fees", format="%.2f"),
                "tpe_amount": st.column_config.NumberColumn("TPE Amount", format="%.2f"),
                "received_on": st.column_config.DateColumn("Date Received", format="DD/MM/YYYY"),
                "credited_in": "Credited In",
                "bank": "Bank Account",
                "payer_name": "Payer",
                "transfer_to_account": "Transfer To Account",
                "credit_note_number": st.column_config.TextColumn("Credit Note Number"),
                "final_invoice_number": st.column_config.NumberColumn("Final Invoice Number", format="%d"),
                "credit_note_reason": "Credit Note Reason",
                "cancels_invoice": "Cancels Invoice",
                "tpe": "Third Party Expenses",
                "tpe_type": None,
                "surveyor_invoice": "Surveyor Invoice",
                "surveyor_invoice_ref": "Surveyor Invoice Ref",
                "invoice_receipt": "Invoice / Receipt",
                "invoice_receipt_type": None,
                "invoice_receipt_ref": None,
                "special_conditions": "Special Conditions",
                "special_conditions_details": "Special Conditions Details",
                "client_confirmation": "Client Confirmation",
                "client_confirmation_written": "Client Confirmation (Written)",
                "approval_written": "Approval (Written)",
                "banking_details": "Banking Details",
                "general_comments": "General Comments",
                "additional_comments": "Additional Comments",
                "comments": "Comments",
                "odoo_invoice_number": None,
                "attachment_list": None,
                "has_attachment": st.column_config.TextColumn("Has Attachment", disabled=True, width="small"),
                "Select": st.column_config.CheckboxColumn("Select", default=False),
            },
            disabled=disabled_columns,
            use_container_width=True,
            hide_index=True,
            key="history_editor_rbac_final"
        )

        state = st.session_state.get("history_editor_rbac_final", {})
        edits = state.get("edited_rows", {})
        
        if edits and any(c not in NON_DB_COLUMNS for ch in edits.values() for c in ch) and edits != st.session_state.get('_global_last_processed_edits'):
            st.session_state['_global_last_processed_edits'] = dict(edits)
            # Invalidate cached df_view so next load is fresh from DB
            if 'df_view_invoice' in st.session_state:
                del st.session_state['df_view_invoice']
            
            conn = get_connection()
            cur = conn.cursor()
            
            try:
                for row_idx, changes in edits.items():
                    original_row = df_view.iloc[row_idx]
                    row_id = original_row["id"]
                    
                    # Check if invoice_number is being set for the first time
                    if 'invoice_number' in changes:
                        old_invoice_num = original_row.get('invoice_number')
                        new_invoice_num = changes['invoice_number']
                        if (pd.isna(old_invoice_num) or old_invoice_num == 0) and new_invoice_num and new_invoice_num != 0:
                            request_user = original_row.get('request_user')
                            our_ref = original_row.get('our_ref', '')
                            invoice_to = original_row.get('invoice_to_name', '')
                            if request_user:
                                send_invoice_ready_notification(request_user, new_invoice_num, our_ref, invoice_to)
                    
                    # Check if credit_note_number is being set for the first time
                    if 'credit_note_number' in changes:
                        old_cn_num = original_row.get('credit_note_number')
                        new_cn_num = changes['credit_note_number']
                        if (pd.isna(old_cn_num) or str(old_cn_num).strip() in ('', '0')) and new_cn_num and str(new_cn_num).strip() not in ('', '0'):
                            request_user = original_row.get('request_user')
                            our_ref = original_row.get('our_ref', '')
                            invoice_to = original_row.get('invoice_to_name', '')
                            if request_user:
                                send_credit_note_ready_notification(request_user, new_cn_num, our_ref, invoice_to)
                    
                    for col, val in changes.items():
                        if col in NON_DB_COLUMNS:
                            continue
                        
                        old_val = original_row[col]
                        
                        # Special handling for numeric columns
                        if col in ['invoice_number', 'final_invoice_number']:
                            if pd.isna(val) or val == '':
                                val = None
                            else:
                                try:
                                    val = int(float(val))
                                except (ValueError, TypeError):
                                    val = None
                        elif col == 'credit_note_number':
                            if pd.isna(val) or str(val).strip() == '':
                                val = None
                            else:
                                val = str(val).strip()
                        
                        log_audit("invoice_requests", col, row_id, old_val, val)
                        cur.execute(f"UPDATE invoice_requests SET {col} = %s WHERE id = %s", (safe_cast(val), safe_cast(row_id)))
                conn.commit()
                st.toast("Changes saved automatically!", icon="✅")
                pass  # No rerun needed - data saved, toast shown
            except Exception as e:
                st.error(f"Update Error: {e}")
            finally:
                cur.close()
                conn.close()

        st.divider()
        st.markdown("#### 📎 Download Attachments")
        import zipfile as _zipfile, io as _io
        _selected = edited_df[edited_df['Select'] == True] if 'Select' in edited_df.columns else pd.DataFrame()
        _sel_ids = [int(r) for r in _selected['id'].tolist()] if not _selected.empty else []
        if st.button('📥 Download Attachments for Selected Rows', key='dl_sel_btn', disabled=len(_sel_ids) == 0):
            _conn_z = get_connection()
            if _conn_z:
                try:
                    _cur_z = _conn_z.cursor()
                    _cur_z.execute('SELECT ia.attachment_name, ia.attachment_data, ir.our_ref FROM invoice_attachments ia JOIN invoice_requests ir ON ia.invoice_request_id = ir.id WHERE ir.id = ANY(%s) ORDER BY ir.our_ref, ia.attachment_number', (_sel_ids,))
                    _rows_z = _cur_z.fetchall()
                    if _rows_z:
                        _buf = _io.BytesIO()
                        with _zipfile.ZipFile(_buf, 'w', _zipfile.ZIP_DEFLATED) as _zf:
                            for _an, _ad, _ref in _rows_z:
                                _safe = str(_ref).replace('/', '_') if _ref else 'unknown'
                                _zf.writestr(f'{_safe}/{_an}', bytes(_ad))
                        st.session_state['dl_zip_bytes'] = _buf.getvalue()
                        st.session_state['dl_zip_refs'] = '_'.join(sorted(set(str(r).replace('/', '_') for r in _selected['our_ref'].tolist()))) if not _selected.empty else 'attachments'
                        st.rerun()
                    else:
                        st.warning('No attachments found for selected rows.')
                    _cur_z.close()
                except Exception as _ez:
                    st.error(f'ZIP Error: {_ez}')
                finally:
                    release_connection(_conn_z)
        if st.session_state.get('dl_zip_bytes'):
            _zip_refs = st.session_state.get('dl_zip_refs', 'attachments')
            def _clear_zip():
                st.session_state.pop('dl_zip_bytes', None)
                st.session_state.pop('dl_zip_refs', None)
            st.download_button(label='⬇️ Download ZIP', data=st.session_state['dl_zip_bytes'], file_name=f'{_zip_refs}.zip', mime='application/zip', key='dl_zip_btn', on_click=_clear_zip)

        # --- Global upload attachments ---
        st.divider()
        st.markdown("#### 📤 Upload Attachments to Selected Rows")
        _gl_upload_files = st.file_uploader(
            "Select files to attach", type=["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"],
            key="gl_upload_att", accept_multiple_files=True
        )
        if st.button('📤 Upload to Selected Rows', key='ul_gl_btn', disabled=len(_sel_ids) == 0 or not _gl_upload_files):
            _conn_gu = get_connection()
            if _conn_gu:
                try:
                    _cur_gu = _conn_gu.cursor()
                    _total = 0
                    for _rid in _sel_ids:
                        for _uf in _gl_upload_files:
                            _uf.seek(0)
                            _cur_gu.execute("SELECT COALESCE(MAX(attachment_number), 0) + 1 FROM invoice_attachments WHERE invoice_request_id = %s", (_rid,))
                            _next_num = _cur_gu.fetchone()[0]
                            _cur_gu.execute(
                                "INSERT INTO invoice_attachments (invoice_request_id, attachment_number, attachment_name, attachment_data) VALUES (%s, %s, %s, %s)",
                                (_rid, _next_num, _uf.name, psycopg2.Binary(_uf.read()))
                            )
                            _total += 1
                    _conn_gu.commit()
                    _cur_gu.close()
                    st.success(f"✅ Uploaded {_total} file(s) to {len(_sel_ids)} row(s)")
                    st.rerun()
                except Exception as _egu:
                    st.error(f'Upload Error: {_egu}')
                finally:
                    release_connection(_conn_gu)

    if get_odoo_client() is not None:
        _global_sync_col1, _global_sync_col2 = st.columns([1, 3])
        with _global_sync_col1:
            _global_sync_days = st.number_input("Sync window (days)", min_value=1, max_value=3650, value=180, key="global_sync_days")
        with _global_sync_col2:
            st.write("")
            st.write("")
            if st.button("🔄 Sync with Odoo", key="odoo_sync_global"):
                with st.spinner("Syncing…"):
                    _upd, _chk = sync_odoo_payment_status(
                        "invoice_requests",
                        invoice_number_col="invoice_number",
                        days=_global_sync_days,
                        credit_note_col="credit_note_number",
                        service_billed_col="service_billed",
                    )
                    # Propagate credit_note_number to the original invoice row
                    _prop_conn = get_connection()
                    if _prop_conn:
                        try:
                            _prop_cur = _prop_conn.cursor()
                            _prop_cur.execute("""
                                UPDATE invoice_requests AS orig
                                SET credit_note_number = cn.credit_note_number
                                FROM invoice_requests AS cn
                                WHERE cn.service_billed = 'CREDIT NOTE'
                                  AND cn.credit_note_number IS NOT NULL
                                  AND cn.cancels_invoice IS NOT NULL
                                  AND orig.invoice_number = cn.cancels_invoice
                                  AND orig.id != cn.id
                                  AND orig.credit_note_number IS DISTINCT FROM cn.credit_note_number
                            """)
                            _prop_conn.commit()
                            _prop_cur.close()
                        finally:
                            release_connection(_prop_conn)
                st.session_state.pop('df_view_invoice', None)
                if _upd:
                    st.session_state['_global_sync_msg'] = ('success', f"✅ {_upd} record(s) synced.")
                elif _chk:
                    st.session_state['_global_sync_msg'] = ('info', "All records are up to date.")
                else:
                    st.session_state['_global_sync_msg'] = ('info', "No Odoo-linked records found for Global.")
                st.rerun()
    if df_view is not None and not df_view.empty:
        _invoice_editor_fragment()

    # =============================================================================
    # TAB 5: ADMIN & AUDIT LOGS
    # =============================================================================

    if user_role == "ADMIN":
        with tab5:
            st.subheader("System Administration")

            with st.expander("Manage User Roles", expanded=True):
                with st.form("user_role_form"):
                    new_email = st.text_input("User Email")
                    new_role = st.selectbox("Assign Role", ["USER", "ADMIN"])
                    if st.form_submit_button("Save User Permissions"):
                        conn = get_connection()
                        if conn:
                            cur = conn.cursor()
                            try:
                                cur.execute("""
                                    INSERT INTO user_permissions (email, role) VALUES (%s, %s)
                                    ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role
                                """, (new_email.lower().strip(), new_role))
                                conn.commit()
                                st.success(f"Updated {new_email} to {new_role}")
                            except Exception as e:
                                st.error(e)
                            finally:
                                conn.close()
                                st.rerun()
            conn = get_connection()
            if conn:
                df_roles = pd.read_sql("SELECT * FROM user_permissions", conn)
                st.dataframe(df_roles, use_container_width=True, hide_index=True)
                conn.close()

            st.divider()
            st.subheader("System Audit Trail")
            conn = get_connection()
            if conn:
                try:
                    cur = conn.cursor()
                    cur.execute("SELECT COUNT(*) FROM audit_logs WHERE timestamp > NOW() - INTERVAL '24 hours'")
                    recent_changes = cur.fetchone()[0]
                    st.metric("Changes (Last 24h)", recent_changes)

                    df_filter_data = pd.read_sql("SELECT DISTINCT user_name, table_name FROM audit_logs", conn)
                    users = df_filter_data["user_name"].unique().tolist()
                    tables = df_filter_data["table_name"].unique().tolist()

                    st.divider()
                    c1, c2, c3 = st.columns(3)
                    with c1: f_user = st.multiselect("Filter by User", options=users)
                    with c2: f_table = st.multiselect("Filter by Table", options=tables)
                    with c3: search_id = st.text_input("Search by Record ID")

                    query = "SELECT timestamp AT TIME ZONE 'UTC' AT TIME ZONE 'ART' as local_time, user_name, table_name, column_name, record_id, old_value, new_value FROM audit_logs WHERE 1=1"
                    params = []
                    if f_user: query += " AND user_name IN %s"; params.append(tuple(f_user))
                    if f_table: query += " AND table_name IN %s"; params.append(tuple(f_table))
                    if search_id: query += " AND record_id = %s"; params.append(int(search_id))
                    query += " ORDER BY local_time DESC LIMIT 1000"

                    df_logs = pd.read_sql(query, conn, params=params if params else None)
                    if not df_logs.empty:
                        df_logs['local_time'] = pd.to_datetime(df_logs['local_time']).dt.strftime('%d/%m/%Y %H:%M:%S')
                        st.dataframe(df_logs, use_container_width=True, hide_index=True)
                    else:
                        st.info("No audit logs found.")
                except Exception as e:
                    st.error(e)
                finally:
                    conn.close()

            st.divider()
            st.subheader("Odoo Sync")

            ODOO_SYNC_TABLES = {
                "Global":       "invoice_requests",
                "SCL":          "scl_invoice_requests",
                "AND":          "anr_invoice_requests",
                "DF":           "df_invoice_requests",
                "BA":           "ba_invoice_requests",
                "LIQUIDADORES": "liq_invoice_requests",
                "Suite":        "suite_invoice_requests",
            }

            st.info("Use the **🔄 Sync with Odoo** button in each form's history section to sync that form.")

            # Show records that have an odoo_move_id for quick overview
            with st.expander("Odoo-linked invoices overview", expanded=False):
                overview_region = st.selectbox(
                    "View region",
                    list(ODOO_SYNC_TABLES.keys()),
                    key="odoo_overview_region",
                )
                overview_table = ODOO_SYNC_TABLES[overview_region]
                conn = get_connection()
                if conn:
                    try:
                        df_odoo = pd.read_sql(
                            f"SELECT id, request_user, odoo_move_id, odoo_payment_state, created_at "
                            f"FROM {overview_table} WHERE odoo_move_id IS NOT NULL "
                            f"ORDER BY created_at DESC LIMIT 100",
                            conn,
                        )
                        if not df_odoo.empty:
                            st.dataframe(df_odoo, use_container_width=True, hide_index=True)
                        else:
                            st.info(f"No Odoo-linked records in {overview_region}.")
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

    # =============================================================================
    # TAB 6: PAYMENTS TRACKER
    # =============================================================================

    if user_role == "ADMIN":
      with tab6:
        st.subheader("Payments Tracker")

        # Get recovery payment data
        df_recovery = get_recovery_payment_data()

        if df_recovery is not None and not df_recovery.empty:
            # Add debited_amount and processed_at columns (initially empty)
            df_recovery['debited_amount'] = 0.0
            df_recovery['processed_at'] = pd.NaT
            df_recovery['debited_date'] = pd.NaT
            
            # Load saved debits from database
            conn = get_connection()
            saved_debits_data = []
            try:
                # Get all saved debits
                df_saved_debits = pd.read_sql("""
                    SELECT reference, debited_amount, transfer_id, processed_at, debited_date 
                    FROM recovery_payment_debits
                """, conn)
                
                # Check for unmatched debits and try to match them
                newly_matched = []
                
                for _, saved_debit in df_saved_debits.iterrows():
                    ref = saved_debit['reference']
                    debit_amt = saved_debit['debited_amount']
                    transfer_id = saved_debit['transfer_id']
                    
                    # If already matched, keep the match
                    if pd.notna(transfer_id):
                        saved_debits_data.append({
                            'reference': ref,
                            'debited_amount': debit_amt,
                            'transfer_id': transfer_id,
                            'processed_at': saved_debit.get('processed_at'),
                            'debited_date': saved_debit.get('debited_date'),
                            'matched': True
                        })
                    else:
                        # Try to find a match in current recovery transfers
                        matched = False
                        for idx, row in df_recovery.iterrows():
                            barbuss_ref = str(row.get('barbuss_reference', '')).strip().upper()
                            if barbuss_ref and barbuss_ref.startswith(ref.upper()):
                                # Found a match!
                                transfer_id = row['id']
                                newly_matched.append((ref, transfer_id))
                                saved_debits_data.append({
                                    'reference': ref,
                                    'debited_amount': debit_amt,
                                    'transfer_id': transfer_id,
                                    'processed_at': saved_debit.get('processed_at'),
                                    'debited_date': saved_debit.get('debited_date'),
                                    'matched': True
                                })
                                matched = True
                                break
                        
                        if not matched:
                            # Still unmatched
                            saved_debits_data.append({
                                'reference': ref,
                                'debited_amount': debit_amt,
                                'transfer_id': None,
                                'processed_at': saved_debit.get('processed_at'),
                                'debited_date': saved_debit.get('debited_date'),
                                'matched': False
                            })
                
                # Update database for newly matched debits
                if newly_matched:
                    cur = conn.cursor()
                    for ref, transfer_id in newly_matched:
                        cur.execute("""
                            UPDATE recovery_payment_debits 
                            SET transfer_id = %s 
                            WHERE reference = %s
                        """, (transfer_id, ref))
                    conn.commit()
                    cur.close()
                    matched_refs = [ref for ref, _ in newly_matched]
                    st.success(f"✅ Auto-matched {len(newly_matched)} previously unmatched debit(s): {', '.join(matched_refs)}")
            except Exception as e:
                # Table might not exist yet, create it
                if "does not exist" in str(e).lower():
                    conn.rollback()
                    cur = conn.cursor()
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS recovery_payment_debits (
                            id SERIAL PRIMARY KEY,
                            reference VARCHAR(255) NOT NULL UNIQUE,
                            debited_amount NUMERIC(15, 2) NOT NULL,
                            transfer_id INTEGER,
                            processed_at TIMESTAMP,
                            debited_date DATE,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    conn.commit()
                    cur.close()
                elif "debited_date" in str(e).lower():
                    # Column doesn't exist yet, add it
                    conn.rollback()
                    cur = conn.cursor()
                    cur.execute("ALTER TABLE recovery_payment_debits ADD COLUMN IF NOT EXISTS debited_date DATE")
                    conn.commit()
                    cur.close()
            finally:
                release_connection(conn)
            
            # Ensure debited_date column exists (migration for existing tables)
            try:
                conn_mig = get_connection()
                cur_mig = conn_mig.cursor()
                cur_mig.execute("ALTER TABLE recovery_payment_debits ADD COLUMN IF NOT EXISTS debited_date DATE")
                conn_mig.commit()
                cur_mig.close()
                release_connection(conn_mig)
            except Exception:
                pass
            
            # Show diagnostic info if available
            if 'last_process_info' in st.session_state:
                info = st.session_state['last_process_info']
                st.info(f"📊 **Last Processing Results:** Found {info['total']} debit(s) - {info['matched']} matched, {info['unmatched']} unmatched")
                if info['unmatched'] > 0:
                    st.warning(f"⚠️ Unmatched references: {', '.join(info['unmatched_refs'])}")
                if st.checkbox("Show detailed diagnostic info"):
                    st.json(info)

            # Bank statement uploader
            st.divider()
            
            # Template download button
            col_upload, col_template = st.columns([3, 1])
            with col_template:
                # Create template DataFrame
                template_df = pd.DataFrame({
                    'Reference': ['SCL-123456', 'AND-654321'],
                    'Amount': [1500.00, 2300.50],
                    'Date': ['2026-01-15', '2026-02-20']
                })
                
                # Convert to Excel in memory
                from io import BytesIO
                buffer = BytesIO()
                with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                    template_df.to_excel(writer, index=False, sheet_name='Bank Statement')
                buffer.seek(0)
                
                st.download_button(
                    label="📥 Download Template",
                    data=buffer,
                    file_name="bank_statement_template.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    help="Download an Excel template with the required headers for uploading debits"
                )
            
            with col_upload:
                bank_statement = st.file_uploader("Upload Bank Statement", type=["csv", "xlsx", "xls"], key="bank_statement_payments_tracker")
            
            if bank_statement:
                if st.button("Process & Save Payment Reconciliation", key="process_payments", type="primary"):
                    try:
                        # Read bank statement
                        if bank_statement.name.endswith('.xls'):
                            df_bank = pd.read_excel(bank_statement, engine='xlrd')
                        elif bank_statement.name.endswith('.xlsx'):
                            df_bank = pd.read_excel(bank_statement, engine='openpyxl')
                        else:
                            df_bank = pd.read_csv(bank_statement)
                        
                        # Process debits only
                        debit_matches = {}
                        
                        for _, bank_row in df_bank.iterrows():
                            # Get debit amount (support new and legacy column names)
                            debit = clean_numeric(bank_row.get('Amount', bank_row.get('Debit', bank_row.get('Cargo', bank_row.get('DEBIT', 0)))))
                            
                            if debit > 0:  # Only process debits
                                # Get reference (direct or extracted from description)
                                raw_ref = str(bank_row.get('Reference', bank_row.get('Description', bank_row.get('Concepto', '')))).strip()
                                extracted_ref = find_ref(raw_ref) or (raw_ref.upper() if raw_ref else None)
                                
                                # Get date from bank row
                                raw_date = bank_row.get('Date', pd.NaT)
                                parsed_date = pd.to_datetime(raw_date, errors='coerce')
                                
                                if extracted_ref:
                                    # Store debit amount and date for this reference
                                    if extracted_ref in debit_matches:
                                        debit_matches[extracted_ref]['amount'] += debit
                                    else:
                                        debit_matches[extracted_ref] = {'amount': debit, 'date': parsed_date}
                        
                        # First, apply previously saved debits to df_recovery
                        if saved_debits_data:
                            for debit_data in saved_debits_data:
                                if debit_data['matched'] and debit_data['transfer_id']:
                                    mask = df_recovery['id'] == debit_data['transfer_id']
                                    if mask.any():
                                        df_recovery.loc[mask, 'debited_amount'] = debit_data['debited_amount']
                                        df_recovery.loc[mask, 'processed_at'] = debit_data.get('processed_at')
                        
                        # Track which debits matched
                        matched_debit_refs = set()
                        
                        # Apply NEW debits to recovery transfers
                        for idx, row in df_recovery.iterrows():
                            barbuss_ref = str(row.get('barbuss_reference', '')).strip().upper()
                            if barbuss_ref:
                                # Check if we have a debit match for this reference
                                for debit_ref, debit_info in debit_matches.items():
                                    if barbuss_ref.startswith(debit_ref.upper()):
                                        df_recovery.at[idx, 'debited_amount'] = debit_info['amount']
                                        df_recovery.at[idx, 'processed_at'] = pd.Timestamp.now()
                                        df_recovery.at[idx, 'debited_date'] = debit_info.get('date')
                                        matched_debit_refs.add(debit_ref)
                                        break
                        
                        # Add unmatched debits (both old and new) as separate rows
                        unmatched_debit_rows = []
                        
                        # Add previously saved unmatched debits
                        if saved_debits_data:
                            for debit_data in saved_debits_data:
                                if not debit_data['matched']:
                                    unmatched_debit_rows.append({
                                        'id': None,
                                        'date_received': pd.NaT,
                                        'client_name': None,
                                        'amount': 0.0,
                                        'barbuss_reference': debit_data['reference'],
                                        'bank': None,
                                        'invoice_number': None,
                                        'invoice_to_name': None,
                                        'send_invoice_to': None,
                                        'invoiced_amount': 0.0,
                                        'debited_amount': debit_data['debited_amount'],
                                        'debited_date': debit_data.get('debited_date'),
                                        'processed_at': debit_data.get('processed_at'),
                                        'Status': 'No Credit Match'
                                    })
                        
                        # Add newly unmatched debits
                        for debit_ref, debit_info in debit_matches.items():
                            if debit_ref not in matched_debit_refs:
                                unmatched_debit_rows.append({
                                    'id': None,
                                    'date_received': pd.NaT,
                                    'client_name': None,
                                    'amount': 0.0,
                                    'barbuss_reference': debit_ref,
                                    'bank': None,
                                    'invoice_number': None,
                                    'invoice_to_name': None,
                                    'send_invoice_to': None,
                                    'invoiced_amount': 0.0,
                                    'debited_amount': debit_info['amount'],
                                    'debited_date': debit_info.get('date'),
                                    'processed_at': pd.Timestamp.now(),
                                    'Status': 'No Credit Match'
                                })
                        
                        if unmatched_debit_rows:
                            df_unmatched_temp = pd.DataFrame(unmatched_debit_rows)
                            df_recovery = pd.concat([df_recovery, df_unmatched_temp], ignore_index=True)
                        
                        # Store in session state for display
                        st.session_state['df_recovery_processed'] = df_recovery
                        
                        # Diagnostic info
                        total_debits = len(debit_matches)
                        matched_count = len(matched_debit_refs)
                        unmatched_count = len(unmatched_debit_rows)
                        
                        # Store diagnostic info in session state
                        st.session_state['last_process_info'] = {
                            'total': total_debits,
                            'matched': matched_count,
                            'unmatched': unmatched_count,
                            'debit_refs': list(debit_matches.keys()),
                            'matched_refs': list(matched_debit_refs),
                            'unmatched_refs': [ref for ref in debit_matches.keys() if ref not in matched_debit_refs]
                        }
                        
                        # Save to database immediately
                        conn = get_connection()
                        cur = conn.cursor()
                        
                        for debit_ref, debit_info in debit_matches.items():
                            # Find if this debit matched a transfer and get its timestamp
                            transfer_id = None
                            processed_at = None
                            for _, row in df_recovery.iterrows():
                                barbuss_ref = str(row.get('barbuss_reference', '')).strip().upper()
                                if barbuss_ref and barbuss_ref.startswith(debit_ref.upper()):
                                    transfer_id = row.get('id')
                                    processed_at = row.get('processed_at')
                                    break
                                elif row.get('barbuss_reference') == debit_ref:
                                    # Unmatched debit row
                                    processed_at = row.get('processed_at')
                            
                            debited_date = debit_info.get('date')
                            debited_date = debited_date.date() if pd.notna(debited_date) else None
                            
                            # Insert or update
                            cur.execute("""
                                INSERT INTO recovery_payment_debits (reference, debited_amount, transfer_id, processed_at, debited_date)
                                VALUES (%s, %s, %s, %s, %s)
                                ON CONFLICT (reference) 
                                DO UPDATE SET debited_amount = EXCLUDED.debited_amount, 
                                              transfer_id = EXCLUDED.transfer_id,
                                              processed_at = EXCLUDED.processed_at,
                                              debited_date = EXCLUDED.debited_date
                            """, (debit_ref, debit_info['amount'], transfer_id, processed_at, debited_date))
                        
                        conn.commit()
                        cur.close()
                        release_connection(conn)
                        
                        st.success(f"Bank statement processed and saved! Found {total_debits} debit(s): {matched_count} matched, {unmatched_count} unmatched.")
                        st.write("Debug: Last process info:", st.session_state['last_process_info'])
                        st.expander("Diagnostic Info").write(st.session_state['last_process_info'])
                        st.rerun()
                        
                    except Exception as e:
                        st.error(f"Error processing bank statement: {e}")
            
            # Use processed dataframe if available (from bank statement processing)
            if 'df_recovery_processed' in st.session_state:
                df_recovery = st.session_state['df_recovery_processed']
            else:
                # Apply saved debits to existing rows
                if saved_debits_data:
                    # First, update existing transfer rows with matched debits
                    for debit_data in saved_debits_data:
                        if debit_data['matched'] and debit_data['transfer_id']:
                            # Update the existing transfer row with the debit amount and timestamp
                            mask = df_recovery['id'] == debit_data['transfer_id']
                            if mask.any():
                                df_recovery.loc[mask, 'debited_amount'] = debit_data['debited_amount']
                                df_recovery.loc[mask, 'processed_at'] = debit_data.get('processed_at')
                                df_recovery.loc[mask, 'debited_date'] = debit_data.get('debited_date')
                    
                    # Then, add only unmatched debits as separate rows
                    unmatched_debit_rows = []
                    for debit_data in saved_debits_data:
                        if not debit_data['matched']:
                            unmatched_debit_rows.append({
                                'id': None,
                                'date_received': pd.NaT,
                                'client_name': None,
                                'amount': 0.0,
                                'barbuss_reference': debit_data['reference'],
                                'bank': None,
                                'invoice_number': None,
                                'invoice_to_name': None,
                                'send_invoice_to': None,
                                'invoiced_amount': 0.0,
                                'debited_amount': debit_data['debited_amount'],
                                'debited_date': debit_data.get('debited_date'),
                                'processed_at': debit_data.get('processed_at'),
                                'Status': 'No Credit Match'
                            })
                    
                    if unmatched_debit_rows:
                        df_unmatched = pd.DataFrame(unmatched_debit_rows)
                        df_recovery = pd.concat([df_recovery, df_unmatched], ignore_index=True)
            
            # Calculate status for each row (only preserve 'No Credit Match' for unmatched debits)
            # First ensure Status column exists
            if 'Status' not in df_recovery.columns:
                df_recovery['Status'] = None
            
            df_recovery['Status'] = df_recovery.apply(
                lambda row: row['Status'] if pd.notna(row['Status']) and row['Status'] == 'No Credit Match'
                else calculate_payment_status(row, row['debited_amount']), 
                axis=1
            )
            
            # Sort by aging ascending (least aging on top)
            df_recovery = df_recovery.sort_values(
                by=['aging'], 
                ascending=[True],
                na_position='last'
            )
            
            # Reorder columns for display
            display_columns = [
                'Status', 'barbuss_reference', 'amount', 'bank', 'date_received', 'aging', 'invoice_number', 'invoice_to_name',
                'transfer_to_account', 'recovered_amount', 'received_amount', 'invoiced_amount',
                'amount_to_be_transferred', 'debited_amount', 'debited_date'
            ]
            
            # Filter to only existing columns
            display_columns = [col for col in display_columns if col in df_recovery.columns]
            df_display = df_recovery[display_columns]

            # --- Filters ---
            _pt_filter_col1, _pt_filter_col2 = st.columns(2)
            with _pt_filter_col1:
                _pt_bank_opts = ["All Banks"] + sorted(df_display['bank'].dropna().unique().tolist()) if 'bank' in df_display.columns else ["All Banks"]
                _pt_bank_filter = st.selectbox("Filter by Bank", _pt_bank_opts, key="pt_bank_filter")
            with _pt_filter_col2:
                _pt_status_opts = ["All Statuses"] + sorted(df_display['Status'].dropna().unique().tolist()) if 'Status' in df_display.columns else ["All Statuses"]
                _pt_status_filter = st.selectbox("Filter by Status", _pt_status_opts, key="pt_status_filter")

            if _pt_bank_filter != "All Banks":
                df_display = df_display[df_display['bank'] == _pt_bank_filter]
            if _pt_status_filter != "All Statuses":
                df_display = df_display[df_display['Status'] == _pt_status_filter]

            # Apply row color styling based on Status
            def color_row(row):
                if row['Status'] == "Match - Invoice Paid":
                    return ['background-color: #90EE90'] * len(row)
                elif row['Status'] == "Pending Payment":
                    return ['background-color: #FFFF99'] * len(row)
                elif row['Status'] == "Check Amounts":
                    return ['background-color: #FFB366'] * len(row)
                else:
                    return [''] * len(row)
            
            styled_df = df_display.style.apply(color_row, axis=1)
            
            st.divider()
            
            # Display data viewer (read-only)
            st.dataframe(
                styled_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "barbuss_reference": "Barbuss Reference",
                    "amount": st.column_config.NumberColumn("Amount", format="%.2f"),
                    "bank": "Bank",
                    "date_received": st.column_config.DateColumn("Date Received", format="DD/MM/YYYY"),
                    "aging": st.column_config.NumberColumn("Aging", format="%d d"),
                    "invoice_number": st.column_config.NumberColumn("Invoice Number", format="%d"),
                    "invoice_to_name": "Invoiced To",
                    "transfer_to_account": "Transfer To Account",
                    "recovered_amount": st.column_config.NumberColumn("Amount Recovered", format="%.2f"),
                    "received_amount": st.column_config.NumberColumn("Amount Received", format="%.2f"),
                    "invoiced_amount": st.column_config.NumberColumn("Amount Invoiced", format="%.2f"),
                    "amount_to_be_transferred": st.column_config.NumberColumn("Amount To Be Transferred", format="%.2f"),
                    "debited_amount": st.column_config.NumberColumn("Amount Debited", format="%.2f"),
                    "debited_date": st.column_config.DateColumn("Debited Date", format="DD/MM/YYYY"),
                    "Status": "Status"
                }
            )
        else:
            st.info("No recovery transfers found.")

# =============================================================================
# SUPPORT BUTTON (VISIBLE ON ALL TABS)
# =============================================================================

st.divider()
st.markdown("")

if st.button(" Need Help? Submit a Support Ticket", type="secondary", use_container_width=False):
    st.session_state.show_support_form = True

if st.session_state.get("show_support_form", False):
    with st.form("support_ticket_form"):
        st.subheader("Submit Support Ticket")
        st.markdown("Your ticket will be submitted to the IT Team.")
        
        ticket_title = st.text_input("Title*", placeholder="Brief description of the issue")
        ticket_description = st.text_area("Description*", placeholder="Provide detailed information about the issue", height=150)
        
        col1, col2 = st.columns([1, 1])
        with col1:
            submit_ticket = st.form_submit_button("Submit Ticket", type="primary", use_container_width=True)
        with col2:
            cancel_ticket = st.form_submit_button("Cancel", use_container_width=True)
        
        if cancel_ticket:
            st.session_state.show_support_form = False
            st.rerun()
        
        if submit_ticket:
            if not ticket_title or not ticket_description:
                st.error("Please fill in both title and description.")
            else:
                try:
                    # Get Jira credentials from secrets
                    jira_api_key = st.secrets["jira"]["api_key"]
                    jira_account_id = st.secrets["jira"]["account_id"]
                    jira_email = st.secrets.get("jira", {}).get("email", "agustin.vela@barbuss.com")
                    
                    # Jira API endpoint
                    url = "https://barbuss.atlassian.net/rest/api/3/issue"
                    
                    # Authentication
                    auth = (jira_email, jira_api_key)
                    
                    # Headers
                    headers = {
                        "Accept": "application/json",
                        "Content-Type": "application/json"
                    }
                    
                    # Payload
                    payload = json.dumps({
                        "fields": {
                            "project": {
                                "key": "BITSM"
                            },
                            "summary": ticket_title,
                            "description": {
                                "type": "doc",
                                "version": 1,
                                "content": [
                                    {
                                        "type": "paragraph",
                                        "content": [
                                            {
                                                "type": "text",
                                                "text": ticket_description
                                            }
                                        ]
                                    },
                                    {
                                        "type": "paragraph",
                                        "content": [
                                            {
                                                "type": "text",
                                                "text": f"\n\nSubmitted by: {current_user}\nFrom: Equali Treasury Tool"
                                            }
                                        ]
                                    }
                                ]
                            },
                            "issuetype": {
                                "name": "Task"
                            },
                            "assignee": {
                                "accountId": jira_account_id
                            }
                        }
                    })
                    
                    # Make the request
                    response = requests.post(url, data=payload, headers=headers, auth=auth)
                    
                    if response.status_code == 201:
                        issue_data = response.json()
                        issue_key = issue_data.get("key", "")
                        st.success(f" Support ticket created successfully! Ticket ID: {issue_key}")
                        st.session_state.show_support_form = False
                        time.sleep(2)
                        st.rerun()
                    else:
                        st.error(f"Failed to create ticket. Status: {response.status_code}")
                        st.error(f"Response: {response.text}")
                        
                except KeyError as e:
                    st.error(f"Missing configuration in secrets.toml: {e}")
                    st.info("Please ensure your .streamlit/secrets.toml file contains:\n\n[jira]\napi_key = \"your-api-key\"\naccount_id = \"712020:b5daed76-80c0-48d9-abf9-5e44629c3829\"\nemail = \"your-email@barbuss.com\"")
                except Exception as e:
                    st.error(f"Error submitting ticket: {e}")

# =============================================================================
# TAB FAKE API: Suite CRM data simulator (populates suite_lander)
# =============================================================================

if False:  # FAKE API disabled for prod — restore: change to `if user_role == "ADMIN":` and add tab_fake_api back to st.tabs()
    with tab_fake_api:
        st.subheader("Fake API — Suite CRM Simulator")
        st.info(
            "This tab simulates the Suite CRM API by writing records directly into **suite_lander**. "
            "Use it to test the Import button in the Suite invoice form. "
            "Remove or restrict this tab once the real API is integrated."
        )

        fa1, fa2 = st.columns([1, 1])

        # ── LEFT: Add / upsert a record ──────────────────────────────────────
        with fa1:
            st.markdown("#### Add / Update a record")
            with st.form("fake_api_form", clear_on_submit=True):
                fa_our_ref        = st.text_input("OUR REFERENCE *", key="fa_our_ref")
                fa_your_ref       = st.text_input("YOUR REFERENCE", key="fa_your_ref")
                fa_client         = st.text_input("CLIENT", key="fa_client")
                fa_send_to        = st.text_input("SEND INVOICE TO", key="fa_send_to")
                fa_rec_group      = st.text_input("RECOVERY GROUP", key="fa_rec_group")
                fa_service_type   = st.text_input("SERVICE TYPE", key="fa_service_type")
                fa_currency       = st.selectbox("CURRENCY", ["USD", "EUR", "GBP", "ARS", "CLP", "COP", "BRL", "MXN", "ZAR", "OTHER"], key="fa_currency")
                fa_request_date   = st.date_input("REQUEST DATE", value=None, key="fa_request_date")
                fa_recovered_amt  = st.number_input("RECOVERED AMOUNT", format="%.2f", key="fa_recovered_amt")
                fa_received_amt   = st.number_input("RECEIVED AMOUNT", format="%.2f", key="fa_received_amt")
                fa_received_on    = st.date_input("RECEIVED ON", value=None, key="fa_received_on")
                fa_credited_in    = st.text_input("CREDITED IN", key="fa_credited_in")
                fa_barbuss_fees   = st.number_input("BARBUSS FEES", format="%.2f", key="fa_barbuss_fees")
                fa_assured        = st.text_input("ASSURED", key="fa_assured")
                fa_payer          = st.text_input("PAYER", key="fa_payer")
                fa_transfer_to    = st.text_input("TRANSFER TO", key="fa_transfer_to")
                fa_conditions     = st.text_area("SPECIFY CONDITIONS", key="fa_conditions", height=80)
                fa_comments       = st.text_area("COMMENTS", key="fa_comments", height=80)

                if st.form_submit_button("Save to suite_lander", type="primary"):
                    if not fa_our_ref or not fa_our_ref.strip():
                        st.warning("Our Reference is required.")
                    else:
                        ensure_suite_lander_table()
                        _fa_conn = get_connection()
                        if _fa_conn:
                            try:
                                _fa_cur = _fa_conn.cursor()
                                # Upsert: update if our_ref already exists, insert otherwise
                                _fa_cur.execute("SELECT id FROM suite_lander WHERE our_ref ILIKE %s LIMIT 1", (fa_our_ref.strip(),))
                                _existing = _fa_cur.fetchone()
                                if _existing:
                                    _fa_cur.execute("""
                                        UPDATE suite_lander SET
                                            updated_at = CURRENT_TIMESTAMP,
                                            request_user = %s, request_date = %s,
                                            your_ref = %s, client = %s, send_invoice_to = %s,
                                            recovery_group = %s, service_type = %s, currency = %s,
                                            recovered_amount = %s, received_amount = %s, received_on = %s,
                                            credited_in = %s, barbuss_fees = %s, assured = %s, payer = %s,
                                            transfer_to = %s, specify_conditions = %s, comments = %s
                                        WHERE our_ref ILIKE %s
                                    """, (
                                        current_user, fa_request_date,
                                        fa_your_ref, fa_client, fa_send_to,
                                        fa_rec_group, fa_service_type, fa_currency,
                                        safe_cast(fa_recovered_amt), safe_cast(fa_received_amt), fa_received_on,
                                        fa_credited_in, safe_cast(fa_barbuss_fees), fa_assured, fa_payer,
                                        fa_transfer_to, fa_conditions or None, fa_comments or None,
                                        fa_our_ref.strip()
                                    ))
                                    st.success(f"Record **{fa_our_ref.strip()}** updated.")
                                else:
                                    _fa_cur.execute("""
                                        INSERT INTO suite_lander (
                                            request_user, request_date, our_ref, your_ref, client,
                                            send_invoice_to, recovery_group, service_type, currency,
                                            recovered_amount, received_amount, received_on, credited_in,
                                            barbuss_fees, assured, payer, transfer_to,
                                            specify_conditions, comments
                                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                    """, (
                                        current_user, fa_request_date, fa_our_ref.strip(), fa_your_ref, fa_client,
                                        fa_send_to, fa_rec_group, fa_service_type, fa_currency,
                                        safe_cast(fa_recovered_amt), safe_cast(fa_received_amt), fa_received_on,
                                        fa_credited_in, safe_cast(fa_barbuss_fees), fa_assured, fa_payer,
                                        fa_transfer_to, fa_conditions or None, fa_comments or None
                                    ))
                                    st.success(f"Record **{fa_our_ref.strip()}** created.")
                                _fa_conn.commit()
                                _fa_cur.close()
                                if 'fa_lander_view' in st.session_state:
                                    del st.session_state['fa_lander_view']
                                st.rerun()
                            except Exception as _fa_e:
                                st.error(f"Error: {_fa_e}")
                            finally:
                                release_connection(_fa_conn)

        # ── RIGHT: View & delete existing records ────────────────────────────
        with fa2:
            st.markdown("#### Existing suite_lander records")

            if st.button("Refresh", key="fa_refresh_btn"):
                if 'fa_lander_view' in st.session_state:
                    del st.session_state['fa_lander_view']
                st.rerun()

            if 'fa_lander_view' not in st.session_state:
                ensure_suite_lander_table()
                _fv_conn = get_connection()
                if _fv_conn:
                    try:
                        _fa_df = pd.read_sql(
                            "SELECT id, our_ref, client, recovery_group, currency, "
                            "recovered_amount, request_date, updated_at "
                            "FROM suite_lander ORDER BY updated_at DESC LIMIT 200",
                            _fv_conn
                        )
                        st.session_state['fa_lander_view'] = _fa_df
                    except Exception as _fv_e:
                        st.error(f"Error loading records: {_fv_e}")
                        st.session_state['fa_lander_view'] = pd.DataFrame()
                    finally:
                        release_connection(_fv_conn)

            _fa_df = st.session_state.get('fa_lander_view', pd.DataFrame())
            if not _fa_df.empty:
                _fa_display = _fa_df.copy()
                _fa_display.insert(0, 'Delete', False)
                _fa_edited = st.data_editor(
                    _fa_display,
                    column_config={
                        "id": None,
                        "Delete": st.column_config.CheckboxColumn("🗑️", default=False, width="small"),
                        "our_ref": "Our Ref",
                        "client": "Client",
                        "recovery_group": "Recovery Group",
                        "currency": "Currency",
                        "recovered_amount": st.column_config.NumberColumn("Recovered Amt", format="%.2f"),
                        "request_date": st.column_config.DateColumn("Request Date", format="DD/MM/YYYY"),
                        "updated_at": st.column_config.DatetimeColumn("Last Updated", format="DD/MM/YYYY HH:mm"),
                    },
                    disabled=["our_ref", "client", "recovery_group", "currency", "recovered_amount", "request_date", "updated_at"],
                    hide_index=True,
                    use_container_width=True,
                    key="fa_lander_editor"
                )
                _to_delete = _fa_edited[_fa_edited['Delete'] == True]
                if not _to_delete.empty:
                    if st.button(f"Delete {len(_to_delete)} selected record(s)", type="primary", key="fa_delete_btn"):
                        _del_ids = [int(r) for r in _to_delete['id'].tolist()]
                        _del_conn = get_connection()
                        if _del_conn:
                            try:
                                _del_cur = _del_conn.cursor()
                                _del_cur.execute("DELETE FROM suite_lander WHERE id = ANY(%s)", (_del_ids,))
                                _del_conn.commit()
                                _del_cur.close()
                                st.success(f"Deleted {len(_del_ids)} record(s).")
                                if 'fa_lander_view' in st.session_state:
                                    del st.session_state['fa_lander_view']
                                st.rerun()
                            except Exception as _del_e:
                                st.error(f"Delete error: {_del_e}")
                            finally:
                                release_connection(_del_conn)
            else:
                st.info("No records in suite_lander yet.")

# =============================================================================
# VERSION FOOTER
# =============================================================================

st.markdown("---")
st.markdown('<p style="text-align: right; color: #666; font-size: 12px;">Ver. 1.3.4</p>', unsafe_allow_html=True)