/**
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     https://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import React, { useState, useEffect, useRef, useMemo } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { Room, RoomEvent } from 'livekit-client';
import { 
  Phone, 
  PhoneOff, 
  User, 
  AlertCircle, 
  ArrowRight, 
  CheckCircle2, 
  Volume2, 
  ExternalLink,
  ArrowLeft
} from 'lucide-react';
import GoogleCloudIcon from './icons/GoogleCloudIcon.jsx';
import GoogleCompassIcon from './icons/GoogleCompassIcon.jsx';
import AnalyticsButton from './AnalyticsButton.jsx';
import GcpInfoModal from './GcpInfoModal.jsx';
import { useSettings } from '../context/SettingsContext.jsx';
import { Joyride, STATUS, EVENTS, ACTIONS } from 'react-joyride';
import { getJoyrideStyles } from '../utils/joyrideStyles.js';
import { logTutorialBeginEvent, logTutorialCompleteEvent } from '../utils/analytics.js';
import { 
  getPendingEscalations, 
  getAgentVoiceToken,
  getCreditCardAccount,
  getCreditCardTransactions,
  reverseCreditCardFee,
  updateCreditCardLimit,
  blockCreditCard,
  completeEscalation
} from '../utils/api.js';
import { DataChannelEvent } from '../utils/constants.js';
import { describeEscalationOffer } from '../utils/escalationProposalContext.js';
import LiveTranscriptPane from './agent-assist/LiveTranscriptPane.jsx';
import CompanionAssistPanel from './agent-assist/CompanionAssistPanel.jsx';
import InboundQueuePanel from './agent-assist/InboundQueuePanel.jsx';
import { CoBrowseControlPanel, SupervisorQuickActions } from './agent-assist/TakeoverActionsPanels.jsx';
import useSupervisorAgentAssist from '../hooks/useSupervisorAgentAssist.js';

export default function AgentSupportDashboard() {
  const { brandColorFrom, resolvedTheme } = useSettings();
  const navigate = useNavigate();
  const location = useLocation();

  // Joyride Tour States
  const [tourRun, setTourRun] = useState(false);
  const [tourKey, setTourKey] = useState(0);
  const [domReady, setDomReady] = useState(false);
  const [escalations, setEscalations] = useState([]);
  const [selectedEscalation, setSelectedEscalation] = useState(null);
  const escalationOffer = describeEscalationOffer(selectedEscalation?.proposal);
  const [isInfoModalOpen, setIsInfoModalOpen] = useState(false);
  
  const [isConnected, setIsConnected] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
  const [activeRoomName, setActiveRoomName] = useState('');
  const [errorMessage, setErrorMessage] = useState('');
  
  const [isProcessing, setIsProcessing] = useState(false);
  const [limitInput, setLimitInput] = useState('');
  const [successMessage, setSuccessMessage] = useState('');
  const [customerAccount, setCustomerAccount] = useState(null);
  const [transactions, setTransactions] = useState([]);
  const [highlightedTxId, setHighlightedTxId] = useState(null);
  
  const roomRef = useRef(null);
  const assist = useSupervisorAgentAssist({ selectedEscalation, isConnected, roomRef });

  useEffect(() => {
    const isCompleted = localStorage.getItem('supervisor-tour-completed') === 'true';
    const params = new URLSearchParams(location.search);
    const forceTour = params.get('tour') === 'true';

    if (forceTour || !isCompleted) {
      setTourRun(true);
    } else {
      setTourRun(false);
    }
  }, [location.search]);

  useEffect(() => {
    const checkElement = setInterval(() => {
      if (document.querySelector('#supervisor-tour-btn')) {
        setDomReady(true);
        clearInterval(checkElement);
      }
    }, 50);
    return () => clearInterval(checkElement);
  }, []);

  // Auto-select first escalation if tour runs and none selected
  useEffect(() => {
    if (tourRun && !selectedEscalation && escalations.length > 0) {
      setSelectedEscalation(escalations[0]);
    }
  }, [tourRun, selectedEscalation, escalations]);

  const steps = useMemo(() => {
    const baseSteps = [
      {
        target: '#supervisor-tour-btn',
        content: "Welcome to the Supervisor Takeover Console! Here, you can monitor ongoing customer-to-AI support sessions and step in via WebRTC voice handoffs.",
        placement: 'bottom-end',
        skipBeacon: true
      },
      {
        target: '#inbound-request-queue',
        content: "Inbound Request Queue: Real-time list of customers requesting escalation. Click on a customer card to inspect their context.",
        placement: 'right',
        skipBeacon: true
      }
    ];

    if (selectedEscalation) {
      return [
        ...baseSteps,
        {
          target: '#takeover-session-header',
          content: "Takeover Controller: Connect live voice rooms by clicking 'Accept Takeover' once a customer thread is selected.",
          placement: 'bottom',
          skipBeacon: true
        },
        {
          target: '#live-chat-history',
          content: "Live Chat Transcript: Review all messages exchanged between the customer and the Gemini AI agent before escalation.",
          placement: 'top',
          skipBeacon: true
        },
        {
          target: '#cobrowse-control-panel',
          content: "Co-Browsing Panel: Highlight transactions or reverse fees to guide the customer. Changes sync instantly on their viewport.",
          placement: 'top',
          skipBeacon: true
        },
        {
          target: '#supervisor-quick-actions',
          content: "Supervisor Quick Actions: Direct admin commands to freeze cards or adjust credit limits immediately.",
          placement: 'top',
          skipBeacon: true
        }
      ];
    } else {
      return [
        ...baseSteps,
        {
          target: '#takeover-session-panel-fallback',
          content: "Takeover Console: When an escalation is active, this center pane displays the live voice controls, chat transcript, co-browsing control panel, and supervisor quick actions.",
          placement: 'left',
          skipBeacon: true
        }
      ];
    }
  }, [selectedEscalation]);

  // Poll for pending escalations every 3 seconds
  useEffect(() => {
    async function fetchEscalations() {
      try {
        const data = await getPendingEscalations();
        setEscalations(data);
      } catch (err) {
        console.error('Failed to poll escalations:', err);
      }
    }

    fetchEscalations();
    const interval = setInterval(fetchEscalations, 3000);
    return () => clearInterval(interval);
  }, []);

  // Fetch transactions and account details for the customer when selected
  useEffect(() => {
    if (selectedEscalation) {
      const targetId = selectedEscalation.customer_id;
      
      // Clear messages
      setErrorMessage('');
      setSuccessMessage('');

      getCreditCardAccount(targetId)
        .then(setCustomerAccount)
        .catch(err => console.error('Failed to load user account:', err));

      getCreditCardTransactions(targetId)
        .then(setTransactions)
        .catch(err => console.error('Failed to load user transactions:', err));
    } else {
      setTransactions([]);
      setCustomerAccount(null);
      setLimitInput('');
      setErrorMessage('');
      setSuccessMessage('');
    }
  }, [selectedEscalation]);

  const handleReverseFee = async (txId) => {
    if (isProcessing || !selectedEscalation) return false;
    setIsProcessing(true);
    setErrorMessage('');
    setSuccessMessage('');
    try {
      const targetId = selectedEscalation.customer_id;
      await reverseCreditCardFee(txId, targetId);
      setSuccessMessage('Fee reversal posted successfully.');
      const txs = await getCreditCardTransactions(targetId);
      setTransactions(txs);
      const acc = await getCreditCardAccount(targetId);
      setCustomerAccount(acc);
      if (roomRef.current) {
        const encoder = new TextEncoder();
        const payload = encoder.encode(JSON.stringify({
          type: DataChannelEvent.FEE_REVERSED,
          cleared_balance: acc.cleared_balance, available_credit: acc.available_credit,
          cleared_balance_cents: acc.cleared_balance_cents,
          available_credit_cents: acc.available_credit_cents
        }));
        await roomRef.current.localParticipant.publishData(payload);
      }
      return true;
    } catch (err) {
      setErrorMessage(err.response?.data?.detail || 'Failed to reverse fee.');
      return false;
    } finally {
      setIsProcessing(false);
    }
  };

  const handleFreezeCard = async () => {
    if (isProcessing || !selectedEscalation || !customerAccount?.cards?.[0]) return false;
    setIsProcessing(true);
    setErrorMessage('');
    setSuccessMessage('');
    try {
      const targetId = selectedEscalation.customer_id;
      const cardToken = customerAccount.cards[0].card_token;
      await blockCreditCard(cardToken, targetId);
      setSuccessMessage('Card blocked successfully.');
      const acc = await getCreditCardAccount(targetId);
      setCustomerAccount(acc);
      if (roomRef.current) {
        const encoder = new TextEncoder();
        const payload = encoder.encode(JSON.stringify({
          type: DataChannelEvent.CARD_STATUS_LOCK,
          status: 'BLOCKED'
        }));
        await roomRef.current.localParticipant.publishData(payload);
      }
      return true;
    } catch (err) {
      setErrorMessage(err.response?.data?.detail || 'Failed to block card.');
      return false;
    } finally {
      setIsProcessing(false);
    }
  };

  const handleUpdateLimit = async () => {
    if (isProcessing || !selectedEscalation || !limitInput) return false;
    setIsProcessing(true);
    setErrorMessage('');
    setSuccessMessage('');
    try {
      const targetId = selectedEscalation.customer_id;
      const limitCents = Math.round(parseFloat(limitInput) * 100);
      await updateCreditCardLimit(limitCents, targetId);
      setSuccessMessage(`Credit limit updated to $${limitInput} successfully.`);
      setLimitInput('');
      const acc = await getCreditCardAccount(targetId);
      setCustomerAccount(acc);
      if (roomRef.current) {
        const encoder = new TextEncoder();
        const payload = encoder.encode(JSON.stringify({
          type: DataChannelEvent.LIMIT_UPDATED,
          credit_limit: acc.credit_limit, available_credit: acc.available_credit,
          credit_limit_cents: acc.credit_limit_cents,
          available_credit_cents: acc.available_credit_cents
        }));
        await roomRef.current.localParticipant.publishData(payload);
      }
      return true;
    } catch (err) {
      setErrorMessage(err.response?.data?.detail || 'Failed to update credit limit.');
      return false;
    } finally {
      setIsProcessing(false);
    }
  };

  // Clean up Room on unmount
  useEffect(() => {
    return () => {
      if (roomRef.current) {
        roomRef.current.disconnect();
      }
    };
  }, []);

  const acceptCall = async (esc) => {
    if (isConnecting || isConnected) return;
    setIsConnecting(true);
    setErrorMessage('');
    
    try {
      // 1. Fetch agent room token from backend
      const { token, room_name } = await getAgentVoiceToken(esc.room_name);
      setActiveRoomName(room_name);
      
      // 2. Initialize LiveKit Room
      const room = new Room({
        adaptiveStream: true,
        dynacast: true,
      });
      roomRef.current = room;

      // 3. Setup track subscription listeners to route customer audio
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === 'audio') {
          console.log('Subscribed to customer audio track');
          const element = track.attach();
          document.body.appendChild(element);
        }
      });

      room.on(RoomEvent.DataReceived, assist.handleRemoteDataPacket);

      room.on(RoomEvent.Disconnected, () => {
        setIsConnected(false);
        setSelectedEscalation(null);
        setActiveRoomName('');
        assist.completeAssistSession();
        // Mark the escalation request as successfully completed in database
        completeEscalation(esc.id).catch(err => {
          console.error(`Failed to mark escalation ${esc.id} as completed on disconnect:`, err);
        });
      });

      // 4. Connect to the room
      const livekitUrl = window.env?.LIVEKIT_URL || "ws://localhost:7880";
      await room.connect(livekitUrl, token);
      console.log(`Agent connected to room: ${room_name}`);

      // 5. Publish microphone audio to speak to customer
      await room.localParticipant.setMicrophoneEnabled(true);

      setIsConnected(true);
      void assist.startAssistForEscalation(esc);
    } catch (err) {
      console.error('Failed to connect agent to room:', err);
      setErrorMessage('Failed to connect to the active WebRTC room.');
    } finally {
      setIsConnecting(false);
    }
  };

  const endCall = () => {
    if (roomRef.current) {
      // Broadcast session end signal to client
      const encoder = new TextEncoder();
      const payload = encoder.encode(JSON.stringify({ type: DataChannelEvent.SESSION_END }));
      roomRef.current.localParticipant.publishData(payload);
      
      roomRef.current.disconnect();
      roomRef.current = null;
    }
    assist.completeAssistSession();
    setIsConnected(false);
    setSelectedEscalation(null);
    setActiveRoomName('');
  };

  const highlightTransaction = async (txId) => {
    if (!roomRef.current) return;
    try {
      console.log('Publishing highlight transaction payload for ID:', txId);
      const encoder = new TextEncoder();
      const payload = encoder.encode(JSON.stringify({
        type: DataChannelEvent.HIGHLIGHT_TRANSACTION,
        id: txId
      }));
      await roomRef.current.localParticipant.publishData(payload);
      setHighlightedTxId(txId);
      
      setTimeout(() => {
        setHighlightedTxId(null);
      }, 4000);
    } catch (err) {
      console.error('Failed to send data channel co-browse payload:', err);
    }
  };

  return (
    <div className="relative pt-24 pb-16 md:pt-28 md:pb-24 px-6 max-w-7xl mx-auto min-h-[calc(100vh-80px)] flex flex-col justify-between text-slate-800 dark:text-slate-100">
      
      {/* Header section */}
      <div className="mb-6 flex justify-between items-center border-b border-slate-200 dark:border-slate-805 pb-4 w-full">
        <div>
          <AnalyticsButton
            analyticsId="agent_support_dashboard_back_to_admin_portal" 
            onClick={() => navigate('/admin')}
            className="inline-flex items-center gap-2 text-sm font-medium text-slate-500 hover:text-slate-900 dark:hover:text-white transition-colors mb-3 group"
          >
            <ArrowLeft className="w-4 h-4 group-hover:-translate-x-1 transition-transform" />
            Back to Admin Portal
          </AnalyticsButton>
          <h1 className="text-3xl font-extrabold tracking-tight bg-gradient-to-r from-slate-900 via-slate-705 to-slate-500 dark:from-white dark:via-slate-200 dark:to-slate-400 bg-clip-text text-transparent">
            Supervisor Takeover Dashboard
          </h1>
          <p className="text-slate-500 dark:text-slate-450 mt-1 text-sm">
            Monitor active credit support AI sessions and execute sub-second live human takeover.
          </p>
        </div>
        
        <div className="flex items-center gap-3">
          <AnalyticsButton
            analyticsId="agent_support_dashboard_take_supervisor_console_tour"
            id="supervisor-tour-btn"
            onClick={() => {
              localStorage.removeItem('supervisor-tour-completed');
              setTourKey(prev => prev + 1);
              setTourRun(true);
            }}
            className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-500 hover:text-slate-900 dark:hover:text-white transition-all active:scale-95 cursor-pointer flex items-center justify-center"
            title="Take Supervisor Console Tour"
          >
            <GoogleCompassIcon className="w-4 h-4 text-emerald-500" />
          </AnalyticsButton>
          {isConnected && !assist.agentAssistEnabled && (
            <div className="bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-500/50 rounded-full px-4 py-1.5 text-xs text-emerald-600 dark:text-emerald-300 font-bold flex items-center gap-2 animate-pulse">
              <Volume2 size={14} className="text-emerald-505 dark:text-emerald-400" />
              Live Voice Room: {activeRoomName}
            </div>
          )}
            <AnalyticsButton
              analyticsId="agent_support_dashboard_gcp_co_browse_integration_info_modal"
              onClick={() => setIsInfoModalOpen(true)}
              className="p-2.5 rounded-2xl hover:bg-slate-800/80 border border-slate-200 dark:border-slate-850 bg-white dark:bg-slate-900 shadow-sm text-slate-400 hover:text-slate-200 transition-all active:scale-95 cursor-pointer flex items-center justify-center"
              title="GCP Co-Browse Integration Info"
            >
              <GoogleCloudIcon className="w-5 h-5 text-indigo-400" />
          </AnalyticsButton>
        </div>
      </div>

      {errorMessage && (
        <div className="bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-505/50 rounded-xl p-4 flex items-center gap-3 mb-6">
          <AlertCircle className="text-red-500 dark:text-red-400 flex-shrink-0" />
          <span className="text-red-700 dark:text-red-200 text-sm">{errorMessage}</span>
        </div>
      )}

      {successMessage && (
        <div className="bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-500/50 rounded-xl p-4 flex items-center gap-3 mb-6">
          <CheckCircle2 className="text-emerald-500 dark:text-emerald-400 flex-shrink-0" size={20} />
          <span className="text-emerald-700 dark:text-emerald-200 text-sm">{successMessage}</span>
        </div>
      )}

      {assist.agentAssistEnabled ? (
        <>
          <InboundQueuePanel
            escalations={escalations}
            selectedEscalation={selectedEscalation}
            isConnected={isConnected}
            onSelectEscalation={setSelectedEscalation}
            variant="strip"
          />
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start flex-grow mb-8">
            <div className="lg:col-span-7 bg-white dark:bg-slate-900/50 backdrop-blur border border-slate-200 dark:border-slate-800 rounded-3xl p-6 flex flex-col justify-between min-h-[540px] shadow-sm">
              {selectedEscalation ? (
                <div className="flex flex-col justify-between h-full gap-5">
                  <div className="flex justify-between items-start border-b border-slate-200 dark:border-slate-800 pb-4" id="takeover-session-header">
                    <div>
                      <h3 className="text-lg font-bold text-slate-900 dark:text-slate-200">Session Context: {selectedEscalation.customer_id}</h3>
                      <p className="text-xs text-indigo-600 dark:text-indigo-400 mt-0.5 font-semibold">Escalation Reason: {selectedEscalation.reason}</p>
                      {escalationOffer && <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">Offer at handoff: {escalationOffer}</p>}
                    </div>
                    {!isConnected ? (
                      <AnalyticsButton
                        analyticsId="agent_support_dashboard_04"
                        onClick={() => acceptCall(selectedEscalation)}
                        disabled={isConnecting}
                        className="flex items-center gap-2 px-6 py-2.5 rounded-full font-bold shadow-lg shadow-indigo-500/20 text-white bg-gradient-to-r from-indigo-600 to-blue-600 hover:from-indigo-500 hover:to-blue-500 transition-all transform active:scale-95 text-sm"
                      >
                        <Phone size={15} />
                        {isConnecting ? 'Connecting Representative...' : 'Accept Takeover'}
                      </AnalyticsButton>
                    ) : (
                      <AnalyticsButton
                        analyticsId="agent_support_dashboard_disconnect_session"
                        onClick={endCall}
                        className="flex items-center gap-2 px-6 py-2.5 rounded-full font-bold shadow-lg shadow-red-500/20 text-white bg-red-600 hover:bg-red-500 transition-all transform active:scale-95 text-sm"
                      >
                        <PhoneOff size={15} />
                        Disconnect Session
                      </AnalyticsButton>
                    )}
                  </div>
                  <LiveTranscriptPane
                    transcript={assist.liveTranscript}
                    preEscalationCount={assist.preEscalationCount}
                    expanded
                  />
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-stretch">
                    <CoBrowseControlPanel
                      isConnected={isConnected}
                      transactions={transactions}
                      highlightedTxId={highlightedTxId}
                      isProcessing={isProcessing}
                      onHighlightTransaction={highlightTransaction}
                      onReverseFee={handleReverseFee}
                      compact
                    />
                    <SupervisorQuickActions
                      customerAccount={customerAccount}
                      limitInput={limitInput}
                      onLimitInputChange={setLimitInput}
                      isProcessing={isProcessing}
                      onFreezeCard={handleFreezeCard}
                      onUpdateLimit={handleUpdateLimit}
                      compact
                    />
                  </div>
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center h-full min-h-[460px] text-slate-400 dark:text-slate-500 italic" id="takeover-session-panel-fallback">
                  <ArrowRight size={48} className="text-slate-300 dark:text-slate-600 mb-3 animate-pulse" />
                  Select an active customer escalation from the queue to view context.
                </div>
              )}
            </div>
            <div className="lg:col-span-5">
              <CompanionAssistPanel
                {...assist}
                isConnected={isConnected}
                transactions={transactions}
                customerAccount={customerAccount}
                limitInput={limitInput}
                isProcessing={isProcessing}
                onFreezeCard={handleFreezeCard}
                onReverseFee={handleReverseFee}
                onUpdateLimit={handleUpdateLimit}
                onMarkActionExecuted={assist.markActionExecuted}
                onSubmitUtterance={assist.submitManualUtterance}
              />
            </div>
          </div>
        </>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-8 items-stretch flex-grow mb-8">
          <InboundQueuePanel
            escalations={escalations}
            selectedEscalation={selectedEscalation}
            isConnected={isConnected}
            onSelectEscalation={setSelectedEscalation}
            variant="sidebar"
          />
          <div className="bg-white dark:bg-slate-900/50 backdrop-blur border border-slate-200 dark:border-slate-800 rounded-3xl p-6 flex flex-col justify-between min-h-[500px] lg:col-span-2 shadow-sm">
            {selectedEscalation ? (
              <div className="flex flex-col justify-between h-full gap-6">
                <div className="flex justify-between items-start border-b border-slate-200 dark:border-slate-800 pb-4" id="takeover-session-header">
                  <div>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-slate-200">Session Context: {selectedEscalation.customer_id}</h3>
                    <p className="text-xs text-indigo-600 dark:text-indigo-400 mt-0.5 font-semibold">Escalation Reason: {selectedEscalation.reason}</p>
                    {escalationOffer && <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">Offer at handoff: {escalationOffer}</p>}
                  </div>
                  {!isConnected ? (
                    <AnalyticsButton
                      analyticsId="agent_support_dashboard_04"
                      onClick={() => acceptCall(selectedEscalation)}
                      disabled={isConnecting}
                      className="flex items-center gap-2 px-6 py-2.5 rounded-full font-bold shadow-lg shadow-indigo-500/20 text-white bg-gradient-to-r from-indigo-600 to-blue-600 hover:from-indigo-500 hover:to-blue-500 transition-all transform active:scale-95 text-sm"
                    >
                      <Phone size={15} />
                      {isConnecting ? 'Connecting Representative...' : 'Accept Takeover'}
                    </AnalyticsButton>
                  ) : (
                    <AnalyticsButton
                      analyticsId="agent_support_dashboard_disconnect_session"
                      onClick={endCall}
                      className="flex items-center gap-2 px-6 py-2.5 rounded-full font-bold shadow-lg shadow-red-500/20 text-white bg-red-600 hover:bg-red-500 transition-all transform active:scale-95 text-sm"
                    >
                      <PhoneOff size={15} />
                      Disconnect Session
                    </AnalyticsButton>
                  )}
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6 flex-grow items-stretch max-h-[350px] overflow-hidden">
                  <LiveTranscriptPane transcript={assist.liveTranscript} />
                  <CoBrowseControlPanel
                    isConnected={isConnected}
                    transactions={transactions}
                    highlightedTxId={highlightedTxId}
                    isProcessing={isProcessing}
                    onHighlightTransaction={highlightTransaction}
                    onReverseFee={handleReverseFee}
                  />
                </div>
                <SupervisorQuickActions
                  customerAccount={customerAccount}
                  limitInput={limitInput}
                  onLimitInputChange={setLimitInput}
                  isProcessing={isProcessing}
                  onFreezeCard={handleFreezeCard}
                  onUpdateLimit={handleUpdateLimit}
                />
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center h-full text-slate-400 dark:text-slate-500 italic" id="takeover-session-panel-fallback">
                <ArrowRight size={48} className="text-slate-300 dark:text-slate-600 mb-3 animate-pulse" />
                Select an active customer escalation from the queue to view context.
              </div>
            )}
          </div>
        </div>
      )}

      <GcpInfoModal
        isOpen={isInfoModalOpen}
        onClose={() => setIsInfoModalOpen(false)}
        title="WebRTC Handoff & Co-Browsing"
      >
        <div className="space-y-4 text-slate-600 dark:text-slate-400 text-sm leading-relaxed">
          <p>
            The <strong>Supervisor Takeover Console</strong> facilitates live WebRTC presenter handoff and co-browsing synchronization.
          </p>
          <p>
            When a customer requests escalation, the AI voice agent submits an escalation request to the database. The supervisor's browser polls the backend, claims the session, and requests a secure WebRTC token to join the customer's LiveKit room.
          </p>
          <p>
            Co-browsing features (such as highlighting transactions) are transmitted as sub-second JSON payloads directly over the WebRTC data channel, updating the customer's viewport immediately.
          </p>
          <div className="bg-slate-50 dark:bg-slate-950 p-4 rounded-2xl border border-slate-100 dark:border-slate-800 space-y-3">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h4 className="font-semibold text-slate-800 dark:text-slate-200 text-xs uppercase tracking-wider">LiveKit Console</h4>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">View real-time room sessions, active participants, and track distribution logs.</p>
              </div>
              <a
                href={`https://console.livekit.io`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-emerald-500 hover:text-emerald-600 font-semibold text-xs shrink-0 hover:underline"
              >
                <span>View Dashboard</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
          </div>
        </div>
      </GcpInfoModal>

      {/* Joyride Onboarding Tour */}
      {tourRun && domReady && steps.length > 0 && (
        <Joyride
          key={tourKey}
          run={tourRun}
          options={{
            scrollOffset: 120
          }}
          steps={steps}
          continuous={true}
          locale={{ last: 'Done' }}
          showSkipButton={true}
          showCloseButton={true}
          onEvent={(data) => {
            const { status, type, action } = data;

            if (type === EVENTS.TOUR_START) {
              logTutorialBeginEvent();
            }

            if (
              [STATUS.FINISHED, STATUS.SKIPPED].includes(status) ||
              type === EVENTS.TOUR_END ||
              action === ACTIONS.CLOSE ||
              action === ACTIONS.SKIP
            ) {
              let outcome = status;
              if (action === ACTIONS.CLOSE && status !== STATUS.FINISHED) {
                outcome = 'abandoned';
              } else if (action === ACTIONS.SKIP && status !== STATUS.FINISHED) {
                outcome = 'skipped';
              }
              logTutorialCompleteEvent(outcome || 'completed');
              setTourRun(false);
              localStorage.setItem('supervisor-tour-completed', 'true');
            }
          }}
          styles={getJoyrideStyles(resolvedTheme, brandColorFrom)}
        />
      )}

    </div>
  );
}
