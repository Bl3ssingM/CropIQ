// ==== GLOBAL STATE ====
let currentChatId = null;
let chatPanelOpen = false;
let menuOpen = false;

// ==== DOM ELEMENTS ====
const fabBtn = document.getElementById('chat-fab-btn');
const panel = document.getElementById('chat-panel');
const closeBtn = document.getElementById('chat-close');
const menuBtn = document.getElementById('chat-menu-btn');
const menuDiv = document.getElementById('chat-menu');
const newChatBtn = document.getElementById('new-chat-btn');
const prevChatsDiv = document.getElementById('previous-chats');
const chatBody = document.getElementById('chat-body');
const chatForm = document.getElementById('chat-form');
const chatInput = document.getElementById('chat-input');
const chatTitle = document.getElementById('chat-title');

// ==== HELPERS ====
function togglePanel() {
    chatPanelOpen = !chatPanelOpen;
    panel.classList.toggle('open', chatPanelOpen);
    fabBtn.style.opacity = chatPanelOpen ? '0' : '1';
    fabBtn.style.transform = chatPanelOpen ? 'scale(0)' : 'scale(1)';
    if (chatPanelOpen && !currentChatId) openChat('new');
}

function toggleMenu() {
    menuOpen = !menuOpen;
    menuDiv.style.display = menuOpen ? 'block' : 'none';
    if (menuOpen) loadRecentChats();
}

function getDashboardContext() {
    const analysisItems = document.querySelectorAll('.analysis-item');
    if (!analysisItems.length) return "The user is on the dashboard but has no recent analyses.";

    const analyses = Array.from(analysisItems).map(item => {
        const task = item.getAttribute('data-task');
        const dateText = item.querySelector('p')?.textContent.split(' - ')[1] || 'Unknown date';
        return `* ${task} (Analyzed on: ${dateText})`;
    });

    return `The user is starting a new chat from their dashboard. Their recent analyses are:\n${analyses.join("\n")}`;
}

// ==== LOAD RECENT CHATS (MODIFIED) ====
async function loadRecentChats() {
    try {
        const resp = await fetch('/api/chat/list');
        if (!resp.ok) throw new Error('Failed to load chats');
        const data = await resp.json();
        
        prevChatsDiv.innerHTML = ''; // Clear previous list
        
        if (!data.chats?.length) {
            prevChatsDiv.innerHTML = '<div class="chat-menu-item-empty">No previous chats</div>';
            return;
        }

        data.chats.forEach(c => {
            // Create container
            const itemDiv = document.createElement('div');
            itemDiv.className = 'chat-menu-item';
            itemDiv.setAttribute('data-chat-id', c.id);

            // Create title
            const titleSpan = document.createElement('span');
            titleSpan.className = 'menu-item-title';
            titleSpan.textContent = c.title.length > 25 ? c.title.substring(0, 25) + '...' : c.title;
            titleSpan.onclick = () => openChat(c.id);

            // Create actions container
            const actionsDiv = document.createElement('div');
            actionsDiv.className = 'chat-menu-actions';

            // Create rename button
            const renameBtn = document.createElement('button');
            renameBtn.className = 'chat-menu-btn-rename';
            renameBtn.innerHTML = '✏️'; // Pencil emoji
            renameBtn.setAttribute('aria-label', 'Rename chat');
            renameBtn.onclick = (e) => {
                e.stopPropagation(); // Don't open chat
                renameChat(c.id, titleSpan);
            };

            // Create delete button
            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'chat-menu-btn-delete';
            deleteBtn.innerHTML = '🗑️'; // Trash emoji
            deleteBtn.setAttribute('aria-label', 'Delete chat');
            deleteBtn.onclick = (e) => {
                e.stopPropagation(); // Don't open chat
                deleteChat(c.id, itemDiv);
            };

            // Assemble
            actionsDiv.appendChild(renameBtn);
            actionsDiv.appendChild(deleteBtn);
            itemDiv.appendChild(titleSpan);
            itemDiv.appendChild(actionsDiv);
            prevChatsDiv.appendChild(itemDiv);
        });
    } catch (error) {
        console.error("Error loading chats:", error);
        prevChatsDiv.innerHTML = '<div class="chat-menu-item-empty">Error loading chats</div>';
    }
}

// ==== RENAME CHAT ====
async function renameChat(chatId, titleElement) {
    const currentTitle = titleElement.textContent.replace('...', '');
    const newTitle = prompt("Enter a new name for this chat:", currentTitle);
    
    if (!newTitle || newTitle.trim() === "" || newTitle.trim() === currentTitle) {
        return; // User cancelled or entered the same/empty name
    }

    // --- Optimistic UI Update ---
    const oldTitleText = titleElement.textContent;
    const truncatedTitle = newTitle.length > 25 ? newTitle.substring(0, 25) + '...' : newTitle;
    titleElement.textContent = truncatedTitle;
    
    // Update main chat title if it's the one currently open
    if (currentChatId === chatId) {
        chatTitle.textContent = newTitle;
    }
    // --- End Optimistic UI ---

    try {
        const resp = await fetch(`/api/chat/rename/${chatId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title: newTitle.trim() })
        });

        if (!resp.ok) throw new Error('Failed to rename chat');
        
        // Success - already updated UI
        const data = await resp.json();
        // Ensure title is consistent with server response
        const serverTruncatedTitle = data.new_title.length > 25 ? data.new_title.substring(0, 25) + '...' : data.new_title;
        titleElement.textContent = serverTruncatedTitle;
        if (currentChatId === chatId) {
            chatTitle.textContent = data.new_title;
        }


    } catch (error) {
        console.error("Error renaming chat:", error);
        alert("Could not rename chat. Please try again.");
        // --- Rollback UI on failure ---
        titleElement.textContent = oldTitleText;
        if (currentChatId === chatId) {
            chatTitle.textContent = oldTitleText.replace('...', '');
        }
    }
}

// ==== DELETE CHAT (MODIFIED for immediate UI update) ====
async function deleteChat(chatId, chatElement) {
    if (!confirm("Are you sure you want to delete this chat permanently?")) {
        return; // User cancelled
    }

    // --- Optimistic UI Update ---
    // 1. Animate and remove the element immediately
    chatElement.style.transition = 'opacity 0.3s ease, transform 0.3s ease, height 0.3s ease';
    chatElement.style.opacity = '0';
    chatElement.style.transform = 'translateX(-20px)';
    chatElement.style.height = '0px';
    chatElement.style.padding = '0';
    chatElement.style.margin = '0';
    
    // Store the element in case we need to add it back
    const parent = chatElement.parentNode;
    const nextSibling = chatElement.nextSibling;
    
    setTimeout(() => {
        chatElement.remove();
        // Check if chat list is now empty
        if (!prevChatsDiv.querySelector('.chat-menu-item')) {
            prevChatsDiv.innerHTML = '<div class="chat-menu-item-empty">No previous chats</div>';
        }
    }, 300);
    
    // 2. If the deleted chat was the one currently open, open a new chat
    if (currentChatId === chatId) {
        openChat('new');
    }
    // --- End Optimistic UI ---

    try {
        const resp = await fetch(`/api/chat/${chatId}`, {
            method: 'DELETE'
        });

        if (!resp.ok) {
            // If the server fails, throw an error to be caught
            throw new Error('Failed to delete chat on server');
        }
        // Success! The UI is already updated.
        
    } catch (error) {
        console.error("Error deleting chat:", error);
        alert("Could not delete chat. Please try again.");
        
        // --- Rollback UI on failure ---
        // Re-add the element to the list
        if (parent) {
             // Remove the "no previous chats" message if it was added
            const emptyMsg = prevChatsDiv.querySelector('.chat-menu-item-empty');
            if (emptyMsg) emptyMsg.remove();
            
            // Reset styles before re-adding
            chatElement.style.opacity = '1';
            chatElement.style.transform = 'translateX(0)';
            chatElement.style.height = null;
            chatElement.style.padding = null;
            chatElement.style.margin = null;

            parent.insertBefore(chatElement, nextSibling);
        }
        // If they were viewing the chat, reload it
        if (currentChatId === chatId) {
            openChat(chatId);
        }
    }
}


// ==== OPEN CHAT ====
async function openChat(chatId = 'new') {
    currentChatId = chatId === 'new' ? null : chatId;
    menuOpen = false;
    menuDiv.style.display = 'none';
    chatBody.innerHTML = '<div class="message bot">Loading...</div>';

    try {
        const resp = await fetch(`/api/chat/${currentChatId || 'new'}`);
        if (!resp.ok) throw new Error('Chat not found or error loading');
        const json = await resp.json();

        chatTitle.textContent = json.title || 'CropIQ Assistant';
        renderMessages(json.messages || []);

        if (!currentChatId && (!json.messages || json.messages.length === 0)) {
            renderMessages([{ text: "Hi! How can I help you with your crop analyses today?", is_user: false, is_html: false }]);
        }
    } catch (error) {
        console.error("Error opening chat:", error);
        chatBody.innerHTML = '<div class="message bot">Error loading chat.</div>';
    }
}

// ==== RENDER MESSAGES (MODIFIED for security + HTML) ====
function renderMessages(msgs) {
    chatBody.innerHTML = '';
    if (!msgs || msgs.length === 0) {
        chatBody.innerHTML = '<div class="message bot" style="text-align: center; color: #777;">Send a message to start...</div>';
    } else {
        msgs.forEach(m => {
            const div = document.createElement('div');
            div.className = `message ${m.is_user ? 'user' : 'bot'}`;
            
            // Your app.py is sending back raw text for user, but HTML for bot
            // We must handle this.
            if (m.is_user) {
                div.textContent = m.text;
            } else {
                // This is a bot message. Check if it's HTML or plain text.
                // The 'is_html' flag is a good practice, but since your backend doesn't add it, we check for HTML tags.
                const isHtml = /<[a-z][\s\S]*>/i.test(m.text);

                if (isHtml) {
                    try {
                        // This safely renders the HTML from your markdown.markdown()
                        div.setHTML(m.text);
                    } catch (e) {
                        // Fallback for browsers that don't support setHTML
                        // This is NOT XSS-safe, but it's the old behavior.
                        // div.innerHTML = m.text; 
                        
                        // A safer fallback is to just show the text
                        div.textContent = m.text.replace(/<[^>]*>?/gm, ''); // Strip tags
                    }
                } else {
                    // It's plain text (like our "Hi! How can I help..." message)
                    div.textContent = m.text;
                }
            }
            chatBody.appendChild(div);
        });
    }
    chatBody.__messages = msgs;
    chatBody.scrollTop = chatBody.scrollHeight;
}


// ==== SEND MESSAGE ====
chatForm.onsubmit = async e => {
    e.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;
    chatInput.value = '';

    const userMsg = { text, is_user: true };
    renderMessages([...(chatBody.__messages || []), userMsg]);

    let context = null;
    if (!currentChatId) context = getDashboardContext();

    const payload = { chat_id: currentChatId, message: text };
    if (context) payload.context = context;

    try {
        const resp = await fetch('/api/chat/send', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        if (!resp.ok) throw new Error('Server error');
        const data = await resp.json();

        // The bot response from app.py is HTML, so we render it as such
        // We will modify renderMessages to handle this
        renderMessages(data.messages);
        chatTitle.textContent = data.title;
        if (!currentChatId) currentChatId = data.chat_id;
    } catch (error) {
        console.error("Error sending message:", error);
        // Add a visible error message to the chat
        const errorMsg = { 
            text: "Sorry, I couldn't send that message. Please try again.", 
            is_user: false 
        };
        renderMessages([...(chatBody.__messages || []), errorMsg]);
    }
};

// ==== EVENT LISTENERS ====
fabBtn.onclick = togglePanel;

closeBtn.onclick = () => {
    chatPanelOpen = false;
    panel.classList.remove('open');
    fabBtn.style.opacity = '1';
    fabBtn.style.transform = 'scale(1)';
};

menuBtn.onclick = toggleMenu;
newChatBtn.onclick = () => openChat('new');

// ==== INITIAL LOAD ====
document.addEventListener('DOMContentLoaded', () => {
    panel.classList.remove('open');
    chatPanelOpen = false;
    fabBtn.style.opacity = '1';
    fabBtn.style.transform = 'scale(1)';
    fabBtn.style.transition = 'opacity 0.2s ease, transform 0.2s ease';
});