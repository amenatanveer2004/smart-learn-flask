document.addEventListener('DOMContentLoaded', function () {
    var clearButton = document.querySelector('[data-chat-clear]');
    var quickActionContainer = document.getElementById('chat-messages');
    var chatForm = document.getElementById('chat-form');
    var userInput = document.getElementById('user-input');
    var messagesContainer = document.getElementById('chat-messages');

    if (!chatForm || !userInput || !messagesContainer) {
        return;
    }

    var isJarvisPage = messagesContainer.classList && messagesContainer.classList.contains('jv-thread');
    var initialMessagesHtml = messagesContainer.innerHTML;

    function escapeHtml(value) {
        return String(value || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/\"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    // Minimal, safe Markdown renderer (ChatGPT-like formatting).
    // Supports: paragraphs, line breaks, - bullets, 1. / 1) lists, **bold**, `inline`, ```code blocks```
    function renderMiniMarkdown(md) {
        var text = String(md || '');
        if (!text.trim()) return '';

        var out = [];
        var parts = text.split(/```/);
        for (var i = 0; i < parts.length; i++) {
            var chunk = parts[i] || '';
            if (i % 2 === 1) {
                // code block
                var code = escapeHtml(chunk.replace(/^\w+\n/, '')); // allow optional language line
                out.push('<pre class="md-pre"><code class="md-code">' + code + '</code></pre>');
                continue;
            }

            var safe = escapeHtml(chunk);

            // inline code
            safe = safe.replace(/`([^`]+)`/g, function (_m, c) {
                return '<code class="md-inline">' + c + '</code>';
            });

            // bold
            safe = safe.replace(/\*\*([^*]+)\*\*/g, function (_m, b) {
                return '<strong>' + b + '</strong>';
            });

            // split into lines and build lists/paragraphs
            var lines = safe.split(/\r?\n/);
            var inUl = false, inOl = false;
            for (var li = 0; li < lines.length; li++) {
                var line = (lines[li] || '').trimEnd();
                var mUl = line.match(/^\-\s+(.*)$/);
                var mOl = line.match(/^\s*(\d+)[\.\)]\s+(.*)$/);

                if (mUl) {
                    if (inOl) { out.push('</ol>'); inOl = false; }
                    if (!inUl) { out.push('<ul class="md-ul">'); inUl = true; }
                    out.push('<li>' + mUl[1] + '</li>');
                    continue;
                }
                if (mOl) {
                    if (inUl) { out.push('</ul>'); inUl = false; }
                    if (!inOl) { out.push('<ol class="md-ol">'); inOl = true; }
                    out.push('<li>' + mOl[2] + '</li>');
                    continue;
                }

                if (inUl) { out.push('</ul>'); inUl = false; }
                if (inOl) { out.push('</ol>'); inOl = false; }

                if (!line) {
                    out.push('<div class="md-spacer"></div>');
                } else {
                    out.push('<p class="md-p">' + line + '</p>');
                }
            }
            if (inUl) out.push('</ul>');
            if (inOl) out.push('</ol>');
        }
        return out.join('');
    }

    function addMessage(text, className, avatarIcon) {
        if (isJarvisPage) {
            var role = className === 'user-message' ? 'user' : 'assistant';
            var msg = document.createElement('div');
            msg.className = 'jv-msg ' + (role === 'user' ? 'jv-msg--user' : 'jv-msg--assistant');

            var avatar = document.createElement('div');
            avatar.className = 'jv-avatar';
            avatar.innerHTML = role === 'user' ? '<i class="fas fa-user" aria-hidden="true"></i>' : '<i class="fas fa-robot" aria-hidden="true"></i>';

            var bubble = document.createElement('div');
            bubble.className = 'jv-bubble';
            bubble.innerHTML = renderMiniMarkdown(text);

            msg.appendChild(avatar);
            msg.appendChild(bubble);
            messagesContainer.appendChild(msg);
            messagesContainer.scrollTop = messagesContainer.scrollHeight;
            return;
        }

        var messageDiv = document.createElement('div');
        messageDiv.classList.add('message', className);

        var avatar = document.createElement('div');
        avatar.className = 'message-avatar';
        avatar.innerHTML = avatarIcon;

        var content = document.createElement('div');
        content.className = 'message-content';
        content.innerHTML = renderMiniMarkdown(text);

        messageDiv.appendChild(avatar);
        messageDiv.appendChild(content);
        messagesContainer.appendChild(messageDiv);
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }

    function showTypingIndicator() {
        if (isJarvisPage) {
            var typing = document.createElement('div');
            typing.className = 'jv-msg jv-msg--assistant';
            typing.id = 'typing-indicator';

            var avatar = document.createElement('div');
            avatar.className = 'jv-avatar';
            avatar.innerHTML = '<i class="fas fa-robot" aria-hidden="true"></i>';

            var bubble = document.createElement('div');
            bubble.className = 'jv-bubble';
            bubble.innerHTML = '<span class="typing-indicator"><span></span><span></span><span></span></span>';

            typing.appendChild(avatar);
            typing.appendChild(bubble);
            messagesContainer.appendChild(typing);
            messagesContainer.scrollTop = messagesContainer.scrollHeight;
            return;
        }

        var typingDiv = document.createElement('div');
        typingDiv.classList.add('message', 'bot-message');
        typingDiv.id = 'typing-indicator';
        typingDiv.innerHTML = '<div class="message-avatar"><i class="fas fa-robot"></i></div><div class="typing-indicator"><span></span><span></span><span></span></div>';
        messagesContainer.appendChild(typingDiv);
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }

    function removeTypingIndicator() {
        var typingIndicator = document.getElementById('typing-indicator');
        if (typingIndicator) {
            typingIndicator.remove();
        }
    }

    function sendMessage() {
        var userText = userInput.value.trim();
        if (!userText) {
            return;
        }

        addMessage(userText, 'user-message', '<i class="fas fa-user"></i>');
        userInput.value = '';
        showTypingIndicator();

        fetch('/chatbot', {
            method: 'POST',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: new URLSearchParams({ message: userText })
        })
            .then(function (response) {
                return response.json().catch(function () { return {}; });
            })
            .then(function (data) {
                removeTypingIndicator();
                var safe = (data && typeof data.response === 'string' && data.response.trim())
                    ? data.response
                    : 'Something went wrong. Please try again.';
                addMessage(safe, 'bot-message', '<i class="fas fa-robot"></i>');
            })
            .catch(function () {
                removeTypingIndicator();
                addMessage('Sorry, I am having trouble responding right now. Please try again.', 'bot-message', '<i class="fas fa-robot"></i>');
            });
    }

    function getQuickActionsHtml() {
        return '<div class="quick-actions">'
            + '<button class="quick-action-btn" data-quick-message="List all courses">List Courses</button>'
            + '<button class="quick-action-btn" data-quick-message="Recommend courses">Recommendations</button>'
            + '<button class="quick-action-btn" data-quick-message="What can you do?">Help</button>'
            + '<button class="quick-action-btn" data-quick-message="Show my assignments">Assignments</button>'
            + '</div>';
    }

    function clearChat() {
        if (isJarvisPage) {
            messagesContainer.innerHTML = initialMessagesHtml;
            return;
        }
        messagesContainer.innerHTML = '<div class="message bot-message"><div class="message-avatar"><i class="fas fa-robot"></i></div><div class="message-content">Chat cleared! How can I help you today?' + getQuickActionsHtml() + '</div></div>';
    }

    // Expose a minimal API so the floating shell can send proactive messages without duplicating logic.
    window.JarvisChat = {
        addBotMessage: function (text) {
            addMessage(text, 'bot-message', '<i class="fas fa-robot"></i>');
        },
        addUserMessage: function (text) {
            addMessage(text, 'user-message', '<i class="fas fa-user"></i>');
        },
        clear: clearChat
    };

    chatForm.addEventListener('submit', function (e) {
        e.preventDefault();
        sendMessage();
    });

    if (clearButton) {
        clearButton.addEventListener('click', clearChat);
    }

    quickActionContainer.addEventListener('click', function (e) {
        var button = e.target.closest('[data-quick-message]');
        if (!button) {
            return;
        }
        userInput.value = button.dataset.quickMessage;
        sendMessage();
    });
});
