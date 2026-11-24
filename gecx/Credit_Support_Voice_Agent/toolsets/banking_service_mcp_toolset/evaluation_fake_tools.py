# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Synthetic banking responses used only when a CES evaluation selects fake mode."""


def fake_tool_call(tool, input, callback_context):
    tool_id = (
        getattr(tool, "tool_id", "")
        or getattr(tool, "id", "")
        or getattr(tool, "name", "")
    )
    if isinstance(tool, dict):
        tool_id = tool.get("id") or tool.get("name") or tool_id
    tool_id = str(tool_id).rsplit("/", 1)[-1]
    # CES supplies MCP tool names with the toolset display-name prefix in
    # managed replays (for example,
    # banking_service_mcp_toolset_get_open_fraud_alert).
    known_tool_ids = (
        "get_open_fraud_alert",
        "propose_fraud_triage",
        "commit_fraud_triage",
        "propose_card_reissue",
        "commit_card_reissue",
        "propose_wallet_provisioning",
        "commit_wallet_provisioning",
        "decide_action_proposal",
        "discover_playbooks",
        "record_playbook_decision",
        "prepare_action_proposal",
        "commit_action_proposal",
        "get_transaction_history",
        "search_knowledge",
    )
    tool_id = next(
        (
            known_tool_id
            for known_tool_id in known_tool_ids
            if tool_id.endswith(known_tool_id)
        ),
        tool_id,
    )
    authorizations = [{'authorization_id': 'eval-auth-1',
      'merchant_name': 'GAME*TEST TOKEN ONLINE',
      'money': {'amount_minor': 499, 'currency_code': 'USD'},
      'billing_money': {'amount_minor': 499, 'currency_code': 'USD'},
      'presentations': {'en-US': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'en-US',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'en-US',
                                              'display_text': 'USD 4.99'}},
                        'es-MX': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'es-MX',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'es-MX',
                                              'display_text': 'USD 4.99'}},
                        'es-ES': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'es-ES',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'es-ES',
                                              'display_text': 'USD 4.99'}},
                        'es-US': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'es-US',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'es-US',
                                              'display_text': 'USD 4.99'}},
                        'fr-CA': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'fr-CA',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'fr-CA',
                                              'display_text': 'USD 4.99'}},
                        'fr-FR': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'fr-FR',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'fr-FR',
                                              'display_text': 'USD 4.99'}},
                        'de-DE': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'de-DE',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'de-DE',
                                              'display_text': 'USD 4.99'}},
                        'pt-BR': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'pt-BR',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'pt-BR',
                                              'display_text': 'USD 4.99'}},
                        'it-IT': {'transaction': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                                  'locale': 'it-IT',
                                                  'display_text': 'USD 4.99'},
                                  'billing': {'money': {'amount_minor': 499, 'currency_code': 'USD'},
                                              'locale': 'it-IT',
                                              'display_text': 'USD 4.99'}}}},
     {'authorization_id': 'eval-auth-2',
      'merchant_name': 'APPLE.COM*ONLINE',
      'money': {'amount_minor': 149900, 'currency_code': 'USD'},
      'billing_money': {'amount_minor': 149900, 'currency_code': 'USD'},
      'presentations': {'en-US': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'en-US',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'en-US',
                                              'display_text': 'USD 1,499.00'}},
                        'es-MX': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'es-MX',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'es-MX',
                                              'display_text': 'USD 1,499.00'}},
                        'es-ES': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'es-ES',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'es-ES',
                                              'display_text': 'USD 1,499.00'}},
                        'es-US': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'es-US',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'es-US',
                                              'display_text': 'USD 1,499.00'}},
                        'fr-CA': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'fr-CA',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'fr-CA',
                                              'display_text': 'USD 1,499.00'}},
                        'fr-FR': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'fr-FR',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'fr-FR',
                                              'display_text': 'USD 1,499.00'}},
                        'de-DE': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'de-DE',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'de-DE',
                                              'display_text': 'USD 1,499.00'}},
                        'pt-BR': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'pt-BR',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'pt-BR',
                                              'display_text': 'USD 1,499.00'}},
                        'it-IT': {'transaction': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                                  'locale': 'it-IT',
                                                  'display_text': 'USD 1,499.00'},
                                  'billing': {'money': {'amount_minor': 149900, 'currency_code': 'USD'},
                                              'locale': 'it-IT',
                                              'display_text': 'USD 1,499.00'}}}},
     {'authorization_id': 'eval-auth-3',
      'merchant_name': 'BEST BUY*MKTPLACE',
      'money': {'amount_minor': 215000, 'currency_code': 'USD'},
      'billing_money': {'amount_minor': 215000, 'currency_code': 'USD'},
      'presentations': {'en-US': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'en-US',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'en-US',
                                              'display_text': 'USD 2,150.00'}},
                        'es-MX': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'es-MX',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'es-MX',
                                              'display_text': 'USD 2,150.00'}},
                        'es-ES': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'es-ES',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'es-ES',
                                              'display_text': 'USD 2,150.00'}},
                        'es-US': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'es-US',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'es-US',
                                              'display_text': 'USD 2,150.00'}},
                        'fr-CA': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'fr-CA',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'fr-CA',
                                              'display_text': 'USD 2,150.00'}},
                        'fr-FR': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'fr-FR',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'fr-FR',
                                              'display_text': 'USD 2,150.00'}},
                        'de-DE': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'de-DE',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'de-DE',
                                              'display_text': 'USD 2,150.00'}},
                        'pt-BR': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'pt-BR',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'pt-BR',
                                              'display_text': 'USD 2,150.00'}},
                        'it-IT': {'transaction': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                                  'locale': 'it-IT',
                                                  'display_text': 'USD 2,150.00'},
                                  'billing': {'money': {'amount_minor': 215000, 'currency_code': 'USD'},
                                              'locale': 'it-IT',
                                              'display_text': 'USD 2,150.00'}}}},
     {'authorization_id': 'eval-auth-4',
      'merchant_name': 'RAZER GOLD GIFT CARD',
      'money': {'amount_minor': 125000, 'currency_code': 'USD'},
      'billing_money': {'amount_minor': 125000, 'currency_code': 'USD'},
      'presentations': {'en-US': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'en-US',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'en-US',
                                              'display_text': 'USD 1,250.00'}},
                        'es-MX': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'es-MX',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'es-MX',
                                              'display_text': 'USD 1,250.00'}},
                        'es-ES': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'es-ES',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'es-ES',
                                              'display_text': 'USD 1,250.00'}},
                        'es-US': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'es-US',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'es-US',
                                              'display_text': 'USD 1,250.00'}},
                        'fr-CA': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'fr-CA',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'fr-CA',
                                              'display_text': 'USD 1,250.00'}},
                        'fr-FR': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'fr-FR',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'fr-FR',
                                              'display_text': 'USD 1,250.00'}},
                        'de-DE': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'de-DE',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'de-DE',
                                              'display_text': 'USD 1,250.00'}},
                        'pt-BR': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'pt-BR',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'pt-BR',
                                              'display_text': 'USD 1,250.00'}},
                        'it-IT': {'transaction': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                                  'locale': 'it-IT',
                                                  'display_text': 'USD 1,250.00'},
                                  'billing': {'money': {'amount_minor': 125000, 'currency_code': 'USD'},
                                              'locale': 'it-IT',
                                              'display_text': 'USD 1,250.00'}}}},
     {'authorization_id': 'eval-auth-5',
      'merchant_name': 'TARGET.COM GIFT CARDS',
      'money': {'amount_minor': 95000, 'currency_code': 'USD'},
      'billing_money': {'amount_minor': 95000, 'currency_code': 'USD'},
      'presentations': {'en-US': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'en-US',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'en-US',
                                              'display_text': 'USD 950.00'}},
                        'es-MX': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'es-MX',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'es-MX',
                                              'display_text': 'USD 950.00'}},
                        'es-ES': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'es-ES',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'es-ES',
                                              'display_text': 'USD 950.00'}},
                        'es-US': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'es-US',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'es-US',
                                              'display_text': 'USD 950.00'}},
                        'fr-CA': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'fr-CA',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'fr-CA',
                                              'display_text': 'USD 950.00'}},
                        'fr-FR': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'fr-FR',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'fr-FR',
                                              'display_text': 'USD 950.00'}},
                        'de-DE': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'de-DE',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'de-DE',
                                              'display_text': 'USD 950.00'}},
                        'pt-BR': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'pt-BR',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'pt-BR',
                                              'display_text': 'USD 950.00'}},
                        'it-IT': {'transaction': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                                  'locale': 'it-IT',
                                                  'display_text': 'USD 950.00'},
                                  'billing': {'money': {'amount_minor': 95000, 'currency_code': 'USD'},
                                              'locale': 'it-IT',
                                              'display_text': 'USD 950.00'}}}}]
    if tool_id == "get_open_fraud_alert":
        output = {
            "success": True,
            "fraud_alert": {
                "fraud_alert_id": "eval-alert-1",
                "status": "OPEN",
                "card_last_four": "0001",
                "suspicious_transactions": authorizations,
                "summary": (
                    "Customer has an active fraud alert on card ending in 0001. "
                    "Flagged transactions are USD 4.99 at GAME*TEST TOKEN ONLINE, "
                    "USD 1,499.00 at APPLE.COM*ONLINE, USD 2,150.00 at BEST "
                    "BUY*MKTPLACE, USD 1,250.00 at RAZER GOLD GIFT CARD, and "
                    "USD 950.00 at TARGET.COM GIFT CARDS."
                ),
            },
            "support_guidance": {
                "source": "knowledge_catalog",
                "topic_ids": ["fraud_golden_path", "replacement_card"],
                "snapshot_id": "eval-catalog-snapshot",
                "content_version": "2.2+2.4+2.5",
            },
        }
    elif tool_id == "propose_fraud_triage":
        output = {
            "success": True,
            "status": "PROPOSED",
            "action_type": "TRIAGE_FRAUD_CASE",
            "contract_version": "fraud-triage.v1",
            "proposal_id": "eval-proposal-1",
            "money_facts": authorizations,
            "card_last_four": "0001",
            "issue_replacement": True,
            "escalate": True,
            "customer_safe_summary": (
                "Confirm that you want to dispute USD 4.99 at GAME*TEST TOKEN ONLINE, "
                "USD 1,499.00 at APPLE.COM*ONLINE, USD 2,150.00 at BEST BUY*MKTPLACE, "
                "USD 1,250.00 at RAZER GOLD GIFT CARD, and USD 950.00 at TARGET.COM "
                "GIFT CARDS on card ending 0001, block the current card, and issue "
                "a replacement."
            ),
        }
    elif tool_id == "commit_fraud_triage":
        output = {
            "success": True,
            "status": "COMMITTED",
            "action_type": "TRIAGE_FRAUD_CASE",
            "contract_version": "fraud-triage.v1",
            "proposal_id": "eval-proposal-1",
            "outcome": "PENDING_SPECIALIST_REVIEW",
            "replacement_card": {
                "new_last_four": "0002",
                "is_virtual": True,
                "status": "ACTIVE",
            },
            "customer_safe_result_summary": (
                "Your fraud report was submitted for specialist review. Five "
                "pending charges were released. Your compromised card was blocked, "
                "and a replacement virtual card ending in 0002 is active. A secure "
                "message with the case details was sent."
            ),
        }
    elif tool_id == "propose_card_reissue":
        output = {
            "success": True,
            "status": "PROPOSED",
            "action_type": "REISSUE_CARD",
            "contract_version": "card-reissue.v1",
            "proposal_id": "eval-reissue-proposal-1",
            "customer_safe_summary": (
                "Confirm that you want to block the card ending 0001 and issue "
                "a replacement virtual card."
            ),
        }
    elif tool_id == "commit_card_reissue":
        output = {
            "success": True,
            "status": "COMMITTED",
            "action_type": "REISSUE_CARD",
            "contract_version": "card-reissue.v1",
            "proposal_id": "eval-reissue-proposal-1",
            "replacement_card": {
                "new_last_four": "0002",
                "is_virtual": True,
                "status": "ACTIVE",
            },
        }
    elif tool_id == "propose_wallet_provisioning":
        output = {
            "success": True,
            "status": "PROPOSED",
            "action_type": "PROVISION_GOOGLE_WALLET",
            "contract_version": "wallet-provisioning.v1",
            "proposal_id": "eval-wallet-proposal-1",
            "customer_safe_summary": (
                "Confirm that you want to queue the virtual card ending 0002 "
                "for Google Wallet."
            ),
        }
    elif tool_id == "commit_wallet_provisioning":
        output = {
            "success": True,
            "status": "COMMITTED",
            "action_type": "PROVISION_GOOGLE_WALLET",
            "contract_version": "wallet-provisioning.v1",
            "proposal_id": "eval-wallet-proposal-1",
            "message": "Virtual card provisioning is queued for Google Wallet.",
            "card_token": "eval-replacement-token",
            "wallet_provider": "GOOGLE_WALLET",
            "wallet_provisioning_status": "QUEUED",
        }
    elif tool_id == "decide_action_proposal":
        decision = str((input or {}).get("decision") or "").strip().upper()
        output = {
            "success": decision in {"DECLINE", "REVISE", "CANCEL"},
            "status": "DECLINED" if decision == "DECLINE" else "INVALIDATED",
            "action_type": "TRIAGE_FRAUD_CASE",
            "contract_version": "fraud-triage.v1",
            "proposal_id": "eval-proposal-1",
            "decision": decision,
            "invalidation_reason": {
                "DECLINE": "CUSTOMER_DECLINED",
                "REVISE": "CUSTOMER_REVISED",
                "CANCEL": "CUSTOMER_CANCELLED",
            }.get(decision),
        }
    elif tool_id == "discover_playbooks":
        output = {
            "success": True, "discovery_id": "eval-limit-discovery",
            "playbooks": [{"playbook_id": "credit-limit-increase", "revision": 1,
                           "digest": "eval-limit-definition", "eligibility": "NOT_CHECKED"}],
        }
    elif tool_id == "record_playbook_decision":
        output = {"success": True,
                  "decision": str((input or {}).get("decision") or "SELECT").strip().upper(),
                  "authorizes_execution": False}
    elif tool_id == "prepare_action_proposal":
        output = {
            "success": True, "status": "PROPOSED", "action_type": "CREDIT_LIMIT_INCREASE",
            "proposal_id": "eval-limit-proposal-1", "contract_version": "credit-limit-increase.v1",
            "customer_safe_summary": "Increase your credit limit from $10,000.00 to $11,250.00. This eligible demo increase takes effect after confirmation.",
            "current_limit": {"amount_minor": 1000000, "currency_code": "USD"},
            "proposed_limit": {"amount_minor": 1125000, "currency_code": "USD"},
            "increase_amount": {"amount_minor": 125000, "currency_code": "USD"},
            "approval_semantics": "DEMO_APPROVED_ON_CONFIRMATION",
        }
    elif tool_id == "commit_action_proposal":
        output = {
            "success": True, "status": "COMMITTED", "action_type": "CREDIT_LIMIT_INCREASE",
            "proposal_id": "eval-limit-proposal-1", "contract_version": "credit-limit-increase.v1",
            "credit_limit": {"amount_minor": 1125000, "currency_code": "USD"},
            "available_credit": {"amount_minor": 1090000, "currency_code": "USD"},
            "message": "Your credit limit is now $11,250.00.",
        }
    elif tool_id == "get_transaction_history":
        output = {
            "success": True,
            "data": [
                {
                    "id": "eval-auth-history-1",
                    "transaction_id": None,
                    "authorization_id": "eval-auth-history-1",
                    "description": "STREAMING SERVICE",
                    "money": {"amount_minor": 1599, "currency_code": "USD"},
                    "billing_money": {"amount_minor": 1599, "currency_code": "USD"},
                    "pending": True,
                    "posted_at": "2026-11-20T12:00:00+00:00",
                    "timestamp": "2026-11-20T12:00:00+00:00",
                },
                {
                    "id": "eval-txn-late-fee-1",
                    "transaction_id": "eval-txn-late-fee-1",
                    "authorization_id": None,
                    "description": "LATE_FEE",
                    "money": {"amount_minor": -4000, "currency_code": "USD"},
                    "billing_money": {"amount_minor": -4000, "currency_code": "USD"},
                    "pending": False,
                    "posted_at": "2026-11-02T09:00:00+00:00",
                    "timestamp": "2026-11-02T09:00:00+00:00",
                },
                {
                    "id": "eval-txn-grocery-1",
                    "transaction_id": "eval-txn-grocery-1",
                    "authorization_id": None,
                    "description": "WHOLE FOODS MARKET",
                    "money": {"amount_minor": -8642, "currency_code": "USD"},
                    "billing_money": {"amount_minor": -8642, "currency_code": "USD"},
                    "pending": False,
                    "posted_at": "2026-10-30T18:20:00+00:00",
                    "timestamp": "2026-10-30T18:20:00+00:00",
                },
            ],
            "total_available": 3,
            "truncated": False,
        }
    elif tool_id == "search_knowledge":
        output = {
            "success": True,
            "snapshot_id": "eval-knowledge-snapshot",
            "snippets": [
                {
                    "cite_key": "eval-card-terms-1",
                    "doc_id": "eval-card-terms",
                    "section_id": "fees",
                    "citation": "Evaluation card terms, Fees",
                    "text_span": (
                        "The late payment fee is up to USD 40.00. There is no "
                        "annual fee on this evaluation card product."
                    ),
                }
            ],
        }
    else:
        return None
    # ToolFakeConfig callbacks return the tool's logical response directly.
    # The MCP transport envelope is added only by the real remote MCP client;
    # returning that envelope here causes CES to expose an empty response to
    # the model during stable replay.
    return output


def fake_get_open_fraud_alert(tool, input, callback_context):
    return fake_tool_call({"id": "get_open_fraud_alert"}, input, callback_context)


def fake_propose_fraud_triage(tool, input, callback_context):
    return fake_tool_call({"id": "propose_fraud_triage"}, input, callback_context)


def fake_commit_fraud_triage(tool, input, callback_context):
    return fake_tool_call({"id": "commit_fraud_triage"}, input, callback_context)


def fake_propose_card_reissue(tool, input, callback_context):
    return fake_tool_call({"id": "propose_card_reissue"}, input, callback_context)


def fake_commit_card_reissue(tool, input, callback_context):
    return fake_tool_call({"id": "commit_card_reissue"}, input, callback_context)


def fake_propose_wallet_provisioning(tool, input, callback_context):
    return fake_tool_call({"id": "propose_wallet_provisioning"}, input, callback_context)


def fake_commit_wallet_provisioning(tool, input, callback_context):
    return fake_tool_call({"id": "commit_wallet_provisioning"}, input, callback_context)


def fake_decide_action_proposal(tool, input, callback_context):
    return fake_tool_call({"id": "decide_action_proposal"}, input, callback_context)


def fake_get_transaction_history(tool, input, callback_context):
    return fake_tool_call({"id": "get_transaction_history"}, input, callback_context)


def fake_search_knowledge(tool, input, callback_context):
    return fake_tool_call({"id": "search_knowledge"}, input, callback_context)
