# Twiggy Genie 🍃
### Order food from any AI assistant, over MCP

Twiggy Genie is an **Agentic AI-powered food-ordering platform** that enables users to discover restaurants, explore menus, manage carts, and place orders through any MCP-compatible AI assistant. It combines personalized food recommendations, conversational interactions, and secure checkout validation to create a seamless AI-driven ordering experience.

## 🔗 Project Links

| Resource | Link |
|---|---|
| GitHub Repository | [Twiggy Genie](https://github.com/Sasmita-biswal967/twiggy-genie) |
| Live Frontend | [Vercel Deployment](https://twiggy-genie-aspivio.vercel.app/) |
| Live Backend API | [Render Deployment](https://twiggy-genie-api-bw1z.onrender.com) |
| API Documentation | [Swagger / OpenAPI](https://twiggy-genie-api-bw1z.onrender.com/docs) |
| MCP Endpoint | [MCP Server](https://twiggy-genie-api-bw1z.onrender.com/mcp) |
| Health Check | [API Health](https://twiggy-genie-api-bw1z.onrender.com/health) |

## ✨ Key Features

- **Agentic AI Food Ordering:** Conversational food discovery and ordering through an AI assistant.
- **MCP Integration:** Exposes food-ordering capabilities as tools through the Model Context Protocol (MCP).
- **Personalized Recommendations:** Considers dietary preferences, allergies, location, and budget.
- **Restaurant Discovery:** Search restaurants and explore their menus.
- **Cart Management:** Add, update, and review items in a shopping cart.
- **Safe Checkout:** Order previews, explicit confirmation, confirmation expiry, and additional approval for high-value orders.
- **Order Management:** Place, track, and cancel orders with ownership validation.
- **Persistent Data:** Stores user and order information using PostgreSQL.

## 🏗️ Architecture

```mermaid
flowchart TD
    A["User"] --> B["AI Assistant"]
    B --> C["MCP Client"]
    C --> D["Twiggy Genie MCP Server"]
    D --> E["Agentic AI Layer"]
    E --> F["FastAPI Backend"]
    F --> G["Restaurant and Menu Services"]
    F --> H["Cart and Checkout"]
    F --> I["Order Management"]
    G --> J[("PostgreSQL - Neon")]
    H --> J
    I --> J
    E --> K["Google Gemini"]
```

## 🛠️ Tech Stack

| Category | Technologies |
|---|---|
| Language | Python |
| Backend | FastAPI, REST APIs |
| AI | Google Gemini, Agentic AI |
| Tool Integration | Model Context Protocol (MCP) |
| Database | PostgreSQL, Neon |
| Deployment | Render, Docker |
| API Documentation | Swagger, OpenAPI |
| MCP Testing | MCP Inspector |
| Dataset | JSON-based restaurant and dish data |

## 🔄 Core Workflow

1. User interacts with an MCP-compatible AI assistant.
2. The assistant invokes Twiggy Genie tools to search restaurants and retrieve menus.
3. The user selects dishes and manages the cart.
4. Twiggy Genie generates an order preview.
5. The user explicitly confirms the order.
6. The backend validates the confirmation and checkout conditions before placing the order.
7. The user can track or cancel eligible orders.

## 🔐 Checkout Safety

Twiggy Genie incorporates validation mechanisms to make ordering safer:

- Explicit user confirmation before order placement.
- Time-limited order preview confirmations.
- Cart validation to reject stale or modified checkout requests.
- Additional approval for orders exceeding the configured high-value threshold.
- Ownership checks for order tracking and cancellation.
- Protection against repeated cancellation requests.

## 🔌 MCP Tools

The MCP server exposes food-ordering operations, including:

| Tool | Description |
|---|---|
| `search_restaurants` | Discover restaurants based on user requirements. |
| `get_menu` | Retrieve a restaurant's menu. |
| `add_to_cart` | Add dishes to the cart. |
| `update_cart` | Update cart items. |
| `view_cart` | Review the current cart. |
| `preview_order` | Generate an order preview. |
| `place_order` | Place an order after confirmation. |
| `track_order` | Track an existing order. |
| `cancel_order` | Cancel an eligible order. |

## 🚀 Running Locally

### 1. Clone the repository

```bash
git clone https://github.com/Sasmita-biswal967/twiggy-genie.git
cd twiggy-genie
```

### 2. Set up the Python environment

```bash
python -m venv venv
```

Activate it:

**Windows**
```powershell
venv\Scripts\activate
```

**Linux / macOS**
```bash
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file and configure the required application settings, including database credentials and your Gemini API key.

Never commit API keys, database credentials, or authentication tokens.

### 5. Start the backend

Run the application using the entry point configured in the project. For example:

```bash
uvicorn app.main:app --reload
```

Open the API documentation at:

```text
http://127.0.0.1:8000/docs
```

> Adjust the working directory and module path if your local project structure differs.

## 🧪 Testing

Run the backend test suite:

```bash
pytest
```

MCP tools can also be tested using [MCP Inspector](https://github.com/modelcontextprotocol/inspector) by connecting to the configured MCP endpoint.

## ☁️ Deployment

The backend is deployed on **Render**, with **Neon PostgreSQL** providing persistent database storage.

- Backend: https://twiggy-genie-api-bw1z.onrender.com
- API documentation: https://twiggy-genie-api-bw1z.onrender.com/docs
- MCP endpoint: https://twiggy-genie-api-bw1z.onrender.com/mcp

## 🎯 Project Focus

`Agentic AI` · `Model Context Protocol` · `MCP Tool Calling` · `FastAPI` · `Google Gemini` · `PostgreSQL` · `Secure Checkout` · `Conversational AI` · `Docker` · `Cloud Deployment`

---

**Twiggy Genie — Making food ordering conversational, personalized, and accessible through AI.**
