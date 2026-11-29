document.addEventListener('DOMContentLoaded', function() {
    // JARVIS is the supported assistant UI. If it's present, do nothing to avoid conflicts.
    if (document.getElementById('jarvis-root')) return;

    const toggleButton = document.getElementById('ai-bot-toggle');
    const botWindow = document.getElementById('ai-bot-window');
    const messagesContainer = document.getElementById('bot-messages');
    const userInput = document.getElementById('user-input');
    const sendButton = document.getElementById('send-btn');
    const micButton = document.getElementById('mic-btn');
    const voiceToggleButton = document.getElementById('voice-toggle-btn');

    // If the AI Mentor markup isn't on this page, don't attach handlers.
    if (!toggleButton || !botWindow || !messagesContainer || !userInput || !sendButton) return;

    const botHeader = botWindow.querySelector('.bot-header');
    const closeButton = botWindow.querySelector('.close-btn');
    if (!closeButton) return;

    toggleButton.addEventListener('click', () => botWindow.classList.toggle('active'));
    closeButton.addEventListener('click', () => botWindow.classList.remove('active'));
    sendButton.addEventListener('click', sendMessage);
    userInput.addEventListener('keydown', (e) => e.key === 'Enter' && sendMessage());

    // Remove dragging functionality for side panel

    function sendMessage() {
        const userText = userInput.value.trim();
        if (userText === '') return;
        addMessage(userText, 'user-message');
        userInput.value = '';
        setTimeout(getBotResponse, 1000);
    }

    function addMessage(text, className) {
        const messageElement = document.createElement('div');
        messageElement.classList.add('chat-message', className);
        messageElement.innerHTML = text.replace(/\n/g, '<br>');
        messagesContainer.appendChild(messageElement);
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }

    function getBotResponse() {
        const lastUserMessage = messagesContainer.querySelector('.user-message:last-child').textContent.toLowerCase();
        let botText = "I can help with assignments and schedules. Try 'What are my assignments?' or 'Create a schedule.'";

        const typingIndicator = document.createElement('div');
        typingIndicator.classList.add('typing-indicator');
        typingIndicator.innerHTML = '<span></span><span></span><span></span>';
        messagesContainer.appendChild(typingIndicator);
        messagesContainer.scrollTop = messagesContainer.scrollHeight;

        // Send AJAX request to backend
        fetch('/chatbot', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
            },
            body: new URLSearchParams({
                'message': lastUserMessage
            })
        })
        .then(function (response) { return response.json().catch(function () { return {}; }); })
        .then(data => {
            messagesContainer.removeChild(typingIndicator);
            const safe = (data && typeof data.response === 'string' && data.response.trim())
                ? data.response
                : "Something went wrong. Please try again.";
            addMessage(safe, 'bot-message');
        })
        .catch(error => {
            messagesContainer.removeChild(typingIndicator);
            addMessage("Sorry, I'm having trouble responding right now.", 'bot-message');
        });
    }

    /**
     * Proactively greets the user only once per session.
     */
    function showWelcomeMessage() {
        // Check if the user has already been greeted in this session
        if (!sessionStorage.getItem('hasBeenGreeted')) {
            const welcomeText = "Welcome back! Your AI Mentor is here. Click me if you need help planning your day.";
            addMessage(welcomeText, 'bot-message');
            botWindow.classList.add('active');

            // Set a flag in sessionStorage so this doesn't run again
            sessionStorage.setItem('hasBeenGreeted', 'true');

            // Automatically close the window after a few seconds
            setTimeout(() => botWindow.classList.remove('active'), 7000);
        }
    }

    // Show the proactive greeting shortly after the page loads (if it's the first visit in the session).
    setTimeout(showWelcomeMessage, 1500);
});
