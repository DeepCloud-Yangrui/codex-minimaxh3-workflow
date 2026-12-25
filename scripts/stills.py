"""Offline still generation in a dedicated process. Exit before launching H3."""
import json
import time
from pathlib import Path

import torch
from PIL import Image
import diffusers

job = json.loads(Path('job.json').read_text())
draft = job['backend'] == 'z_turbo'
model = Path.home() / ('Z-image/models/Z-Image-Turbo' if draft else 'Qwen-image2.1')
if draft:
    class StagedZ(diffusers.ZImagePipeline):
        @property
        def _execution_device(self):
            return torch.device('cuda:0')

    pipeline = StagedZ
    pipe = pipeline.from_pretrained(str(model), torch_dtype=torch.bfloat16, local_files_only=True,
                                    low_cpu_mem_usage=False)
else:
    pipeline = diffusers.QwenImage21Pipeline
    pipe = pipeline.from_pretrained(str(model), torch_dtype=torch.bfloat16, local_files_only=True)
    pipe.enable_model_cpu_offload(device='cuda:0')
pipe.set_progress_bar_config(disable=True)
options = dict(guidance_scale=0.0) if draft else {}
if not draft:
    pipe.vae.enable_tiling()
    pipe.vae.enable_slicing()
report = {}
for label, key in [('first', ''), ('last', 'last_')]:
    if not job.get(key + 'image_prompt'):
        continue
    seed = job[key + 'image_seed']
    reference = ('input/reference.png' if job.get('reference_image') else None) if label=='first' else 'input/first.png'
    if reference and not draft:
        options['image'] = Image.open(reference).convert('RGB')
    start = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        if draft:
            pipe.transformer.to('cpu')
            pipe.vae.to('cpu')
            pipe.text_encoder.to('cuda')
            embeds = pipe.encode_prompt(prompt=[job[key+'image_prompt']], device=torch.device('cuda'),
                                        do_classifier_free_guidance=False)[0]
            pipe.text_encoder.to('cpu')
            torch.cuda.empty_cache()
            pipe.transformer.to('cuda')
            pipe.vae.to('cuda')
            options['prompt_embeds'] = embeds
        else:
            options['prompt'] = job[key+'image_prompt']
        picture = pipe(width=job['width'], height=job['height'],
                       num_inference_steps=job['image_steps'],
                       generator=torch.Generator('cuda').manual_seed(seed), **options).images[0]
    if picture.size != (job['width'], job['height']):
        raise ValueError(f'Unexpected image size {picture.size}')
    picture.save('input/' + label + '.png')
    report[label] = dict(pipeline=pipeline.__name__, reference=None if draft else reference, seed=seed, steps=job['image_steps'],
                         seconds=round(time.monotonic()-start, 2),
                         peak_MiB=round(torch.cuda.max_memory_allocated()/2**20))
    Path('images.json').write_text(json.dumps(report, indent=2))
    print(label, report[label], flush=True)
