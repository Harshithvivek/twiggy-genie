# Twiggy MCP Tools

The MCP server is mounted at `http://127.0.0.1:8000/mcp` and requires `Authorization: Bearer <JWT>`.

| Tool | Input | Behavior |
| --- | --- | --- |
| `search_restaurants` | city, cuisine, diet, budget, minimum_rating, maximum_delivery_eta | Searches imported restaurants and relevant available dishes. |
| `get_menu` | restaurant_id | Returns imported menu dishes and safety metadata. |
| `add_to_cart` | dish_id, quantity | Sets a dish quantity using database prices and backend safety checks. |
| `view_cart` | none | Returns the authenticated user's cart, database subtotal and charge summary. |
| `preview_order` | delivery_address optional | Validates the cart and creates a user-bound expiring confirmation token. |
| `place_order` | confirmation_token | Requires explicit confirmation and uses the existing order transaction logic. |
| `track_order` | order_id | Retrieves only an owned order. |
| `cancel_order` | order_id | Cancels only an owned order in a permitted lifecycle state. |

The server reuses the existing commerce route functions and models rather than duplicating cart or order business logic.
