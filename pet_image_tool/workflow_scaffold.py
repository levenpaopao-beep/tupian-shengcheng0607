from __future__ import annotations


def build_starter_comfyui_template() -> dict:
    return {
        "workflow_id": "comfyui-starter-pet-scene",
        "engine_mode": "comfyui_http",
        "endpoint": "http://127.0.0.1:8188/prompt",
        "upload_inputs": True,
        "history_timeout_seconds": 900,
        "history_poll_interval_seconds": 2,
        "starter_only": True,
        "description": "Self-generated starter ComfyUI API workflow scaffold for pet apparel scene generation.",
        "supported_subcategories": ["春夏T恤", "马甲"],
        "views": ["front", "back", "side"],
        "required_inputs": [
            "product_front",
            "product_back",
            "product_side",
            "model_front",
            "model_back",
            "model_side",
        ],
        "prompt_template": {
            "3": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {
                    "ckpt_name": "v1-5-pruned-emaonly-fp16.safetensors",
                },
            },
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": (
                        "{{prompt.positive}}\n\n"
                        "commercial ecommerce pet apparel photo, {{job.view}} view, one {{job.model_breed}} dog model wearing {{job.product_name}}, "
                        "{{job.subcategory}}, scene: {{rule.scene}}, mapped asset scene: {{job.scene_id}}, "
                        "model library prompt: {{model.prompt}}, model constraints: {{model.constraints}}, "
                        "scene library prompt: {{scene.prompt}}, scene constraints: {{scene.constraints}}, "
                        "lighting: {{rule.light}}, props and background: {{rule.elements}}, visual style: {{rule.style}}, "
                        "product focus: {{rule.focus}}, constraints: {{rule.constraints}}, "
                        "front/back/side anchor rules: {{anchor.rules}}, "
                        "preserve the dog pose, body shape, facial identity, fur color, garment silhouette, rainbow fringe vest details, "
                        "sharp product texture, natural fit, realistic shadows, clean composition, ecommerce catalog quality"
                    ),
                    "clip": ["3", 1],
                },
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": "{{prompt.negative}}, blurry, deformed, extra limbs, wrong clothing details, wrong breed, bad anatomy",
                    "clip": ["3", 1],
                },
            },
            "10": {
                "class_type": "LoadImage",
                "inputs": {
                    "image": "{{input.product_view}}",
                },
            },
            "11": {
                "class_type": "LoadImage",
                "inputs": {
                    "image": "{{input.model_view}}",
                },
            },
            "12": {
                "class_type": "LoadImage",
                "inputs": {
                    "image": "{{scene.background}}",
                },
            },
            "20": {
                "class_type": "VAEEncode",
                "inputs": {
                    "pixels": ["11", 0],
                    "vae": ["3", 2],
                },
            },
            "21": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": 20260606,
                    "steps": 28,
                    "cfg": 6.5,
                    "sampler_name": "euler",
                    "scheduler": "normal",
                    "denoise": 0.38,
                    "model": ["3", 0],
                    "positive": ["6", 0],
                    "negative": ["7", 0],
                    "latent_image": ["20", 0],
                },
            },
            "22": {
                "class_type": "VAEDecode",
                "inputs": {
                    "samples": ["21", 0],
                    "vae": ["3", 2],
                },
            },
            "23": {
                "class_type": "SaveImage",
                "inputs": {
                    "filename_prefix": "pet_scene_starter",
                    "images": ["22", 0],
                },
            },
        },
        "notes": [
            "This starter scaffold is intentionally conservative and uses common ComfyUI node types.",
            "LoadImage nodes 10/11/12 establish the placeholder contract for product, model, and scene references.",
            "The default graph will queue on a plain ComfyUI server, but real production quality usually needs custom reference-control nodes.",
            "Replace the checkpoint name and extend the graph with your installed IPAdapter / reference nodes as needed.",
        ],
    }
